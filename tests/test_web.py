from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.db import transaction
from expnote.tensorboard_live import (
    TensorboardLiveError,
    fetch_tensorboard_charts,
    group_tensorboard_scalars,
    load_cached_tensorboard_chart,
)
from expnote.wandb_live import (
    WandbLiveError,
    fetch_wandb_charts,
    group_wandb_history,
    load_cached_wandb_chart,
    parse_wandb_run_url,
)
from expnote.web import (
    _INDEX_HTML,
    _active_run_ids,
    _doc_runs,
    _docs,
    _runs,
    _topics,
    create_app,
    render_markdown,
)

runner = CliRunner()


def _workspace(tmp_path: Path) -> None:
    assert (
        runner.invoke(
            cli_app, ["init", "--workspace-dir", str(tmp_path / ".expnote")]
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "moc",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--moc-id",
                "baseline",
                "--title",
                "Baseline MOC",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "topic",
                "add",
                "CalQL",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--moc-id",
                "baseline",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--moc-id",
                "baseline",
                "--topic",
                "CalQL",
                "--run-id",
                "wandb123",
                "--purpose",
                "Train baseline",
                "--result",
                "Running",
                "--analysis",
                "## Finding\n\n```text\nstable\n```",
                "--metadata-json",
                '{"seed":1}',
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "doc",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--doc-id",
                "summary",
                "--moc-id",
                "baseline",
                "--title",
                "Summary",
                "--run-id",
                "wandb123",
                "--body",
                "Cross-run note",
            ],
        ).exit_code
        == 0
    )


def _route(app, path: str, method: str | None = None):
    return next(
        item
        for item in app.routes
        if getattr(item, "path", None) == path
        and (method is None or method in getattr(item, "methods", set()))
    )


def _events(tmp_path: Path) -> list[dict[str, object]]:
    events_path = tmp_path / ".expnote" / "events.jsonl"
    return [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_web_queries_expose_sql_moc_and_run_detail(tmp_path):
    _workspace(tmp_path)
    with transaction(tmp_path) as conn:
        topics = _topics(conn, "baseline")
        docs = _docs(conn, moc_id="baseline")
        runs = _runs(conn, moc_id="baseline")
        doc_runs = _doc_runs(conn, "summary")

    assert topics[0]["title"] == "CalQL"
    assert docs[0]["id"] == "summary"
    assert runs[0]["id"] == "wandb123"
    assert runs[0]["moc_id"] == "baseline"
    assert runs[0]["topic_title"] == "CalQL"
    assert runs[0]["metadata"] == {"seed": 1}
    assert doc_runs[0]["run_id"] == "wandb123"
    assert doc_runs[0]["relation"] == ""


def test_web_get_endpoints_work_with_readonly_database(tmp_path):
    _workspace(tmp_path)
    db_path = tmp_path / ".expnote" / "expnote.sqlite"
    db_path.chmod(0o444)
    app = create_app(tmp_path)

    try:
        assert _route(app, "/api/mocs").endpoint()[0]["id"] == "baseline"
        assert _route(app, "/api/runs").endpoint()[0]["id"] == "wandb123"
        assert (
            _route(app, "/api/runs/{run_id}").endpoint("wandb123")["id"]
            == "wandb123"
        )
        assert _route(app, "/api/docs").endpoint()[0]["id"] == "summary"
        assert _route(app, "/api/docs/{doc_id}").endpoint("summary")["id"] == "summary"
    finally:
        db_path.chmod(0o644)


def test_web_patch_run_updates_editable_fields_and_logs_event(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    before = _route(app, "/api/runs/{run_id}", "GET").endpoint("wandb123")

    data = _route(app, "/api/runs/{run_id}", "PATCH").endpoint(
        "wandb123",
        {
            "expected_updated_at": before["updated_at"],
            "purpose": "New purpose",
            "relation": "See [[wandb123]]",
            "result": "Solved",
            "analysis": "New analysis",
        },
    )

    assert data["purpose"] == "New purpose"
    assert data["relation"] == "See [[wandb123]]"
    assert 'href="#/run/wandb123"' in data["relation_html"]
    assert data["result"] == "Solved"
    assert data["analysis"] == "New analysis"
    with transaction(tmp_path) as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", ("wandb123",)).fetchone()
    assert row["purpose"] == "New purpose"
    assert _events(tmp_path)[-1]["type"] == "run.update"


def test_web_patch_doc_updates_editable_fields_and_logs_event(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    before = _route(app, "/api/docs/{doc_id}", "GET").endpoint("summary")

    data = _route(app, "/api/docs/{doc_id}", "PATCH").endpoint(
        "summary",
        {
            "expected_updated_at": before["updated_at"],
            "title": "New Summary",
            "body": "Body with [[wandb123]]",
        },
    )

    assert data["title"] == "New Summary"
    assert data["body"] == "Body with [[wandb123]]"
    assert 'href="#/run/wandb123"' in data["body_html"]
    with transaction(tmp_path) as conn:
        row = conn.execute("SELECT * FROM docs WHERE id = ?", ("summary",)).fetchone()
    assert row["title"] == "New Summary"
    assert row["body"] == "Body with [[wandb123]]"
    assert _events(tmp_path)[-1]["type"] == "doc.update"


def test_web_patch_rejects_stale_updated_at_without_event(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    before_events = _events(tmp_path)

    with pytest.raises(HTTPException) as excinfo:
        _route(app, "/api/runs/{run_id}", "PATCH").endpoint(
            "wandb123",
            {"expected_updated_at": "stale", "purpose": "Changed"},
        )

    assert excinfo.value.status_code == 409
    with transaction(tmp_path) as conn:
        row = conn.execute(
            "SELECT purpose FROM runs WHERE id = ?", ("wandb123",)
        ).fetchone()
    assert row["purpose"] == "Train baseline"
    assert _events(tmp_path) == before_events


def test_web_patch_rejects_unknown_and_non_editable_fields(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    run = _route(app, "/api/runs/{run_id}", "GET").endpoint("wandb123")
    doc = _route(app, "/api/docs/{doc_id}", "GET").endpoint("summary")

    with pytest.raises(HTTPException) as run_excinfo:
        _route(app, "/api/runs/{run_id}", "PATCH").endpoint(
            "wandb123",
            {"expected_updated_at": run["updated_at"], "status": "finished"},
        )
    with pytest.raises(HTTPException) as doc_excinfo:
        _route(app, "/api/docs/{doc_id}", "PATCH").endpoint(
            "summary",
            {"expected_updated_at": doc["updated_at"], "metadata": {"x": 1}},
        )

    assert run_excinfo.value.status_code == 400
    assert "Unsupported fields" in run_excinfo.value.detail
    assert doc_excinfo.value.status_code == 400
    assert "Unsupported fields" in doc_excinfo.value.detail


def test_web_patch_missing_records_return_404(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)

    with pytest.raises(HTTPException) as run_excinfo:
        _route(app, "/api/runs/{run_id}", "PATCH").endpoint(
            "missing",
            {"expected_updated_at": "now", "purpose": "Changed"},
        )
    with pytest.raises(HTTPException) as doc_excinfo:
        _route(app, "/api/docs/{doc_id}", "PATCH").endpoint(
            "missing",
            {"expected_updated_at": "now", "title": "Changed"},
        )

    assert run_excinfo.value.status_code == 404
    assert doc_excinfo.value.status_code == 404


def test_web_stats_endpoint_reports_status_and_weekly_counts(tmp_path):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--moc-id",
                "baseline",
                "--topic",
                "CalQL",
                "--run-id",
                "wandb456",
                "--status",
                "finished",
            ],
        ).exit_code
        == 0
    )
    app = create_app(tmp_path)

    data = _route(app, "/api/stats").endpoint()
    by_status = {row["status"]: row["count"] for row in data["by_status"]}
    assert by_status == {"running": 1, "finished": 1}
    assert sum(row["count"] for row in data["by_week"]) == 2


def test_web_doc_body_replaces_chart_placeholders(tmp_path):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "doc",
                "update",
                "summary",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--body",
                "Before\n\n{{ chart:eval_return }}\n\nAfter",
            ],
        ).exit_code
        == 0
    )
    app = create_app(tmp_path)

    data = _route(app, "/api/docs/{doc_id}").endpoint("summary")

    assert "Before" in data["body_html"]
    assert "After" in data["body_html"]
    assert 'data-chart-id="eval_return"' in data["body_html"]
    assert "{{ chart:eval_return }}" not in data["body_html"]


def test_web_doc_series_chart_reads_csv_and_downsamples(tmp_path):
    _workspace(tmp_path)
    chart_dir = tmp_path / ".expnote" / "doc-assets" / "summary"
    chart_dir.mkdir(parents=True)
    (chart_dir / "metrics.csv").write_text(
        "\n".join(
            [
                "step,eval/return,eval/success_rate",
                "1,10,0.1",
                "2,20,0.2",
                "3,30,0.3",
            ]
        ),
        encoding="utf-8",
    )
    (chart_dir / "charts.json").write_text(
        json.dumps(
            [
                {
                    "id": "eval_return",
                    "title": "Eval Return",
                    "type": "series",
                    "source": "metrics.csv",
                    "x": "step",
                    "y": ["eval/return", "eval/success_rate"],
                    "max_points": 2,
                }
            ]
        ),
        encoding="utf-8",
    )
    app = create_app(tmp_path)

    data = _route(app, "/api/docs/{doc_id}/charts/{chart_id}").endpoint(
        "summary", "eval_return"
    )

    assert data["available"] is True
    assert data["type"] == "series"
    assert data["original_points"] == 3
    assert data["returned_points"] == 2
    assert [trace["name"] for trace in data["plotly"]["data"]] == [
        "eval/return",
        "eval/success_rate",
    ]
    assert data["plotly"]["data"][0]["x"] == [1.0, 3.0]
    assert data["plotly"]["data"][0]["y"] == [10.0, 30.0]


def test_web_doc_chart_rejects_paths_outside_doc_assets(tmp_path):
    _workspace(tmp_path)
    chart_dir = tmp_path / ".expnote" / "doc-assets" / "summary"
    chart_dir.mkdir(parents=True)
    (chart_dir / "charts.json").write_text(
        json.dumps(
            [
                {
                    "id": "bad",
                    "type": "series",
                    "source": "../metrics.csv",
                    "x": "step",
                    "y": ["return"],
                }
            ]
        ),
        encoding="utf-8",
    )
    app = create_app(tmp_path)

    data = _route(app, "/api/docs/{doc_id}/charts/{chart_id}").endpoint(
        "summary", "bad"
    )

    assert data["available"] is False
    assert data["reason"] == "invalid_path"


def test_web_doc_python_chart_uses_cached_outputs_and_refreshes(tmp_path):
    _workspace(tmp_path)
    chart_dir = tmp_path / ".expnote" / "doc-assets" / "summary"
    chart_dir.mkdir(parents=True)
    (chart_dir / "curve.png").write_bytes(b"cached")
    (chart_dir / "curve.plotly.json").write_text(
        json.dumps({"data": [{"type": "scatter", "x": [1], "y": [1]}]}),
        encoding="utf-8",
    )
    (chart_dir / "plot.py").write_text(
        "\n".join(
            [
                "from pathlib import Path",
                "Path('curve.png').write_bytes(b'refreshed')",
                "Path('curve.plotly.json').write_text("
                "'{\"data\":[{\"type\":\"scatter\",\"x\":[2],\"y\":[4]}]}'"
                ")",
            ]
        ),
        encoding="utf-8",
    )
    (chart_dir / "charts.json").write_text(
        json.dumps(
            [
                {
                    "id": "custom",
                    "title": "Custom",
                    "type": "python",
                    "script": "plot.py",
                    "png": "curve.png",
                    "plotly": "curve.plotly.json",
                }
            ]
        ),
        encoding="utf-8",
    )
    app = create_app(tmp_path)
    endpoint = _route(app, "/api/docs/{doc_id}/charts/{chart_id}").endpoint
    refresh = _route(app, "/api/docs/{doc_id}/charts/{chart_id}/refresh").endpoint

    cached = endpoint("summary", "custom")
    assert cached["available"] is True
    assert cached["cached"] is True
    assert cached["plotly"]["data"][0]["x"] == [1]

    refreshed = refresh("summary", "custom")
    assert refreshed["available"] is True
    assert refreshed["cached"] is False
    assert refreshed["plotly"]["data"][0]["x"] == [2]
    assert (chart_dir / "curve.png").read_bytes() == b"refreshed"


def test_web_markdown_renderer_escapes_raw_html():
    rendered = render_markdown("<script>alert(1)</script>\n\n**ok**")

    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<strong>ok</strong>" in rendered


def test_web_markdown_renderer_links_active_run_ids():
    rendered = render_markdown(
        "compare [[run1]] with run2, [[missing]], `run1`, and /tmp/run2",
        {"run1", "run2"},
    )

    assert '<a href="#/run/run1" data-run-link="run1">run1</a>' in rendered
    assert '<a href="#/run/run2" data-run-link="run2">run2</a>' in rendered
    assert "<code>run1</code>" in rendered
    assert "/tmp/run2" in rendered
    assert "[[missing]]" not in rendered
    assert "missing" in rendered


def test_web_queries_include_linked_text_html(tmp_path):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--purpose",
                "compare wandb123",
                "--relation",
                "see [[missing]] and wandb123",
                "--analysis",
                "analysis wandb123",
            ],
        ).exit_code
        == 0
    )
    with transaction(tmp_path) as conn:
        active_run_ids = _active_run_ids(conn)
        runs = _runs(conn, moc_id="baseline", active_run_ids=active_run_ids)

    assert 'href="#/run/wandb123"' in runs[0]["purpose_html"]
    assert "missing" in runs[0]["relation_html"]
    assert "[[missing]]" not in runs[0]["relation_html"]


def test_web_index_disables_browser_cache(tmp_path):
    app = create_app(tmp_path)
    route = next(route for route in app.routes if getattr(route, "path", None) == "/")

    response = route.endpoint()

    assert response.headers["Cache-Control"] == "no-store"


def test_web_static_assets_conditional_get(tmp_path):
    from fastapi.testclient import TestClient

    client = TestClient(create_app(tmp_path, research=False))
    for path in ("/assets/i18n.js", "/assets/plotly.min.js"):
        first = client.get(path)
        assert first.status_code == 200, path
        etag = first.headers["etag"]
        assert etag.startswith('"') and etag.endswith('"')
        cached = client.get(path, headers={"If-None-Match": etag})
        assert cached.status_code == 304, path
        assert cached.content == b""
        assert cached.headers["etag"] == etag
        stale = client.get(path, headers={"If-None-Match": '"stale"'})
        assert stale.status_code == 200, path
        assert stale.content == first.content


def test_web_index_lazy_plotly_icons_and_startup(tmp_path):
    # No blocking external/head scripts; Plotly + locale load on demand.
    assert '<script src="/assets/plotly.min.js">' not in _INDEX_HTML
    assert '<script src="/assets/plotly-locale-zh-cn.js">' not in _INDEX_HTML
    assert "https://" not in _INDEX_HTML
    assert "async function ensurePlotly()" in _INDEX_HTML
    assert "async function ensurePlotlyLocale()" in _INDEX_HTML
    assert "Plotly.register(window.ExpnotePlotlyZhCn)" in _INDEX_HTML
    # Local inline icons replace the former icon-script dependency.
    assert "window.lucide" not in _INDEX_HTML
    assert "document.querySelectorAll('i[data-lucide]')" in _INDEX_HTML
    assert "purgeStalePlots" in _INDEX_HTML
    # Single startup: setting the default hash via location would fire a
    # second hashchange render; replaceState does not.
    assert "history.replaceState(null, '', '#/')" in _INDEX_HTML
    home_start = _INDEX_HTML.index("async function loadHome")
    home_end = _INDEX_HTML.index("function weeklyRunBars", home_start)
    home = _INDEX_HTML[home_start:home_end]
    assert "Promise.all" in home
    assert "const [, cache, runStats, benchmarks]" in home
    assert "routeApi(seq, '/api/wandb/cache')" in home
    assert "routeApi(seq, '/api/stats')" in home
    assert "routeApi(seq, '/api/benchmarks')" in home
    assert "routeController?.abort()" in _INDEX_HTML
    assert "signal: routeController.signal" in _INDEX_HTML
    assert "routeStale(seq)" in _INDEX_HTML
    # Doc charts try lazy Plotly first and only then fall back to the PNG.
    payload_start = _INDEX_HTML.index("async function renderDocChartPayload")
    payload = _INDEX_HTML[
        payload_start : _INDEX_HTML.index("function docChartMeta", payload_start)
    ]
    assert payload.index("await ensurePlotly()") < payload.index("data.png_url")


def test_web_index_reload_scroll_restoration_is_adaptive_and_user_cancellable():
    start = _INDEX_HTML.index("Reload scroll restoration")
    helper = _INDEX_HTML[start : _INDEX_HTML.index("const I18nApi", start)]
    # Manual restoration at boot, reload detection, and bfcache skip.
    manual = 'if ("scrollRestoration" in history) history.scrollRestoration = "manual";'
    assert manual in helper
    nav_type = 'performance.getEntriesByType?.("navigation")?.[0]?.type === "reload"'
    assert nav_type in helper
    assert "performance?.navigation?.type === 1" in helper
    assert 'window.addEventListener("pageshow"' in helper
    assert "e.persisted" in helper
    # Per-tab session snapshots only (never localStorage for scroll), bounded.
    assert '"expnote.runs.scroll.v1"' in helper
    assert "sessionStorage.getItem(SCROLL_STORE_KEY)" in helper
    assert "sessionStorage.setItem(SCROLL_STORE_KEY" in helper
    assert "localStorage" not in helper
    assert "SCROLL_MAX_ROUTES = 25" in helper
    assert "SCROLL_TTL_MS = 30 * 60 * 1000" in helper
    fields = (
        "y,", "maxScroll,", "scrollHeight,", "viewportW:", "viewportH,",
        "ratio:", "asideTop:", "ts:",
    )
    for field in fields:
        assert field in helper
    assert 'window.location.hash || "#/"' in helper
    assert "requestAnimationFrame" in helper
    assert "150" in helper
    assert helper.count('addEventListener("scroll", scheduleScrollCapture') == 2
    assert 'window.addEventListener("pagehide", flushScrollCapture)' in helper
    assert '"visibilitychange"' in helper and '"hidden"' in helper
    # Capture is suppressed while renderRoute loads / a restore is settling.
    assert "if (scrollBlockCapture || !scrollCurrentRouteKey) return;" in helper
    render_start = _INDEX_HTML.index("async function renderRoute()")
    render_end = _INDEX_HTML.index("const LOCAL_ICONS", render_start)
    render = _INDEX_HTML[render_start:render_end]
    assert "scrollBlockCapture = true;" in render
    assert "scrollBootReload || popstateFresh" in render
    assert "scrollPopstateAt <= 250" in render
    assert "startScrollRestore(restoreSnap, restoreKey)" in render
    assert "scrollRouteKey() === restoreKey" in render
    assert "top: 0" in render
    begin_start = _INDEX_HTML.index("function beginRoute()")
    begin_end = _INDEX_HTML.index("function routeStale", begin_start)
    begin = _INDEX_HTML[begin_start:begin_end]
    assert "cancelScrollRestore();" in begin
    # Adaptive target computation.
    assert "s.y <= 120" in helper
    assert "s.ratio < 0.01" in helper
    assert "newMax <= 0" in helper
    assert "s.maxScroll - s.y <= 8" in helper
    assert "> 0.10" in helper and "> 0.25" in helper
    assert "s.ratio * newMax" in helper
    assert "scrollClamp(s.y, 0, newMax)" in helper
    assert 'behavior: "instant"' in helper
    assert "window.scrollTo(0, targetY)" in helper
    assert "side.scrollTop = scrollClamp(s.asideTop" in helper
    # Short ResizeObserver settle window for late chart rendering.
    assert "ResizeObserver" in helper
    assert "1500" in helper
    assert "setTimeout(finishScrollRestore, 200)" in helper
    assert "Math.abs(h - restore.lastH) <= 8" in helper
    # Golden rule of user agency: trusted input cancels any pending restore.
    cancel_events = (
        '"wheel"', '"touchstart"', '"touchmove"', '"pointerdown"', '"keydown"',
    )
    for event_name in cancel_events:
        assert event_name in helper
    assert "e.isTrusted" in helper
    assert "cancelScrollRestoreOnInput" in helper
    for key_name in ("ArrowDown", "PageDown", "Home", "End"):
        assert key_name in helper
    assert '"popstate"' in helper
    # P2-3: capture is keyed by the mounted route, never the live hash, so a
    # pending flush after a hash mutation cannot poison the incoming route.
    assert "scrollCurrentRouteKey = null" in helper
    capture_start = helper.index("function captureScrollNow()")
    capture_end = helper.index("function scheduleScrollCapture()", capture_start)
    capture = helper[capture_start:capture_end]
    assert "key = scrollCurrentRouteKey" in capture
    assert "scrollRouteKey()" not in capture
    assert "!scrollCurrentRouteKey" in capture
    assert "scrollCurrentRouteKey = restoreKey;" in render
    assert render.index("scrollCurrentRouteKey = restoreKey;") < render.index(
        "startScrollRestore(restoreSnap, restoreKey)"
    )
    nav_start = _INDEX_HTML.index("function navigate(hash)")
    navigate = _INDEX_HTML[nav_start : _INDEX_HTML.index("let mocsPromise", nav_start)]
    assert navigate.index("flushOutgoingScrollCapture();") < navigate.index(
        "scrollBlockCapture = true;"
    ) < navigate.index("window.location.hash = hash;")
    assert "function flushOutgoingScrollCapture()" in helper
    flush_outgoing = (
        "if (!scrollBlockCapture && scrollCurrentRouteKey) "
        "flushScrollCapture();"
    )
    assert flush_outgoing in helper
    popstate_start = helper.index('window.addEventListener("popstate"')
    popstate_line = helper[popstate_start : helper.index("\n", popstate_start)]
    assert popstate_line.index("flushOutgoingScrollCapture();") < popstate_line.index(
        "scrollBlockCapture = true;"
    )
    assert "function renderRouteOnHashChange()" in _INDEX_HTML
    hashchange = _INDEX_HTML[
        _INDEX_HTML.index("function renderRouteOnHashChange()") : _INDEX_HTML.index(
            "window.addEventListener('hashchange', renderRouteOnHashChange);"
        )
    ]
    assert hashchange.index("flushOutgoingScrollCapture();") < hashchange.index(
        "scrollBlockCapture = true;"
    ) < hashchange.index("renderRoute();")
    # P2-4: a trusted gesture during loading cancels the not-yet-started
    # restore (pre-mount), not only an already-active settle.
    assert "scrollUserCancelled = false" in helper
    assert "scrollUserCancelled = false;" in begin
    cancel_start = helper.index("function cancelScrollRestoreOnInput(e)")
    cancel_fn = helper[cancel_start : helper.index("\n", cancel_start)]
    assert "scrollUserCancelled = true;" in cancel_fn
    assert "if (scrollActiveRestore) cancelScrollRestore();" in cancel_fn
    assert "e.isTrusted && scrollActiveRestore" not in helper
    assert "!scrollUserCancelled" in render
    assert render.index("!scrollUserCancelled") < render.index(
        "startScrollRestore(restoreSnap, restoreKey)"
    )
    cap_line = helper[helper.index("restore.cap = setTimeout") :]
    cap_line = cap_line[: cap_line.index("\n")]
    assert "1500" in cap_line
    assert "finishScrollRestore()" in cap_line
    assert "applyScrollRestore(snap)" not in cap_line
    # P2-6: same-route re-renders preserve scroll instead of resetting to top.
    assert "const prevKey = scrollCurrentRouteKey;" in render
    assert "const curKey = scrollRouteKey();" in render
    assert "prevKey === curKey" in render
    assert "!scrollBootReload" in render and "!popstateFresh" in render
    same_start = render.index("else if (sameRoute)")
    same_branch = render[same_start : render.index("else {", same_start)]
    assert "const savedSameRouteY = sameRoute ? (window.scrollY || 0) : 0;" in render
    assert "top: savedSameRouteY" in same_branch
    assert "top: 0" not in same_branch
    assert same_start < render.index("top: 0")
    assert "if (route() === hash)" in navigate
    # No external CDNs introduced by the helper.
    assert "https://" not in _INDEX_HTML


def test_web_index_has_routes_and_topic_table_without_metadata():
    assert "https://unpkg.com/lucide" not in _INDEX_HTML
    assert "window.lucide" not in _INDEX_HTML
    assert "LOCAL_ICONS" in _INDEX_HTML
    assert "function refreshIcons()" in _INDEX_HTML
    hashchange_listener = (
        "window.addEventListener('hashchange', "
        "renderRouteOnHashChange)"
    )
    assert hashchange_listener in _INDEX_HTML
    assert "history.back()" in _INDEX_HTML
    assert "#/topic/" in _INDEX_HTML
    assert "#/run/" in _INDEX_HTML
    assert "#/doc/" in _INDEX_HTML
    assert "MOC overview" in _INDEX_HTML
    assert "All runs" in _INDEX_HTML
    assert "All docs" in _INDEX_HTML
    assert 'data-lucide="layout-dashboard"' in _INDEX_HTML
    assert 'data-lucide="arrow-left"' in _INDEX_HTML
    assert 'table data-table="topic-runs"' in _INDEX_HTML
    assert '<col class="col-purpose">' in _INDEX_HTML
    assert '<col class="col-relation">' in _INDEX_HTML
    assert '<col class="col-result">' in _INDEX_HTML
    assert 'data-cell="purpose"' in _INDEX_HTML
    assert 'data-cell="relation"' in _INDEX_HTML
    assert "table-layout: auto" in _INDEX_HTML
    assert '<option value="running"' in _INDEX_HTML
    assert '<option value="finished"' in _INDEX_HTML
    assert '<option value="failed"' in _INDEX_HTML
    assert "enum.run.${raw}" in _INDEX_HTML
    assert 'data-run-status="${esc(raw)}"' in _INDEX_HTML
    assert "[data-run-status]" in _INDEX_HTML
    assert "reasonMessage(item.reason, item.message || '')" in _INDEX_HTML
    assert "data-reason" in _INDEX_HTML
    assert "nth-child" not in _INDEX_HTML
    assert '<th data-i18n="runs.table.relation">' in _INDEX_HTML
    topic_table_start = _INDEX_HTML.index('table data-table="topic-runs"')
    topic_table_end = _INDEX_HTML.index("</table>", topic_table_start)
    assert "metadata" not in _INDEX_HTML[topic_table_start:topic_table_end]
    assert "topic_title" not in _INDEX_HTML[topic_table_start:topic_table_end]
    assert 'table data-table="doc-runs"' in _INDEX_HTML
    assert "r.run_id" in _INDEX_HTML
    assert "r.purpose_html" in _INDEX_HTML
    assert "r.relation_html" in _INDEX_HTML
    assert "r.result_html" in _INDEX_HTML
    doc_run_func_start = _INDEX_HTML.index("function docRunTable")
    doc_run_func_end = _INDEX_HTML.index("function docTable", doc_run_func_start)
    assert "showRole" in _INDEX_HTML[doc_run_func_start:doc_run_func_end]
    assert "showNote" in _INDEX_HTML[doc_run_func_start:doc_run_func_end]
    assert "<colgroup>" not in _INDEX_HTML[doc_run_func_start:doc_run_func_end]
    assert 'table[data-table="topic-runs"] { min-width: 1080px' in _INDEX_HTML
    assert (
        'table[data-table="doc-runs"] { min-width: 100%; table-layout: auto; }'
        in _INDEX_HTML
    )
    doc_run_table_start = _INDEX_HTML.index('table data-table="doc-runs"')
    doc_run_table_end = _INDEX_HTML.index("</table>", doc_run_table_start)
    assert "topic_title" not in _INDEX_HTML[doc_run_table_start:doc_run_table_end]


def test_web_index_formats_run_detail_as_reading_sections():
    assert 'class="run-sections"' in _INDEX_HTML
    assert "detail-grid" not in _INDEX_HTML
    assert '<ul class="metadata-list">' in _INDEX_HTML
    assert "key === 'wandb_url'" in _INDEX_HTML
    assert 'target="_blank" rel="noreferrer"' in _INDEX_HTML


def test_wandb_run_url_parsing_accepts_run_urls():
    ref = parse_wandb_run_url(
        "https://wandb.ai/entity-name/project-name/runs/abc123?workspace=user"
    )

    assert ref.entity == "entity-name"
    assert ref.project == "project-name"
    assert ref.run_id == "abc123"
    assert ref.path == "entity-name/project-name/abc123"


def test_wandb_history_groups_numeric_non_system_metrics():
    groups = group_wandb_history(
        [
            {
                "_step": 1,
                "_timestamp": 10,
                "eval/return": 12.5,
                "train/loss": 0.4,
                "system/gpu.0.memory": 50,
                "notes": "warmup",
            },
            {
                "_step": 2,
                "eval/return": 18.0,
                "train/loss": 0.25,
                "success_rate": 0.5,
            },
        ]
    )

    by_name = {group["name"]: group for group in groups}
    assert set(by_name) == {"eval", "metrics", "train"}
    assert by_name["eval"]["charts"][0]["metric"] == "eval/return"
    assert by_name["eval"]["charts"][0]["x"] == [1.0, 2.0]
    assert by_name["eval"]["charts"][0]["y"] == [12.5, 18.0]
    assert by_name["metrics"]["charts"][0]["metric"] == "success_rate"
    assert all(
        chart["metric"] != "system/gpu.0.memory"
        for group in groups
        for chart in group["charts"]
    )


def test_web_wandb_endpoint_reports_missing_url(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/wandb"
    )

    response = route.endpoint("wandb123")

    assert response == {
        "available": False,
        "reason": "missing_wandb_url",
        "message": "This run does not have metadata.wandb_url.",
    }


def test_wandb_finished_runs_use_local_cache(tmp_path, monkeypatch):
    calls = 0

    def fake_live(url: str, *, samples: int):
        nonlocal calls
        calls += 1
        return {
            "available": True,
            "cached": False,
            "run_path": "entity/project/run1",
            "samples": samples,
            "groups": [{"name": "eval", "charts": []}],
        }

    monkeypatch.setattr("expnote.wandb_live.fetch_live_wandb_charts", fake_live)
    cache_dir = tmp_path / "cache"

    first = fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/run1",
        run_id="run1",
        status="finished",
        cache_dir=cache_dir,
    )
    second = fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/run1",
        run_id="run1",
        status="finished",
        cache_dir=cache_dir,
    )

    assert first["cached"] is False
    assert second["cached"] is True
    assert calls == 1
    assert len(list(cache_dir.glob("*.json"))) == 1


def test_wandb_force_refresh_ignores_and_overwrites_cache(tmp_path, monkeypatch):
    calls = 0

    def fake_live(url: str, *, samples: int):
        nonlocal calls
        calls += 1
        return {
            "available": True,
            "cached": False,
            "run_path": "entity/project/run1",
            "samples": samples,
            "groups": [{"name": "eval", "charts": [{"metric": f"call{calls}"}]}],
        }

    monkeypatch.setattr("expnote.wandb_live.fetch_live_wandb_charts", fake_live)
    cache_dir = tmp_path / "cache"

    fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/run1",
        run_id="run1",
        status="finished",
        cache_dir=cache_dir,
    )
    refreshed = fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/run1",
        run_id="run1",
        status="finished",
        cache_dir=cache_dir,
        force=True,
    )

    assert calls == 2
    assert refreshed["cached"] is False
    assert refreshed["groups"][0]["charts"][0]["metric"] == "call2"
    cached = load_cached_wandb_chart(cache_dir, "run1")
    assert cached["groups"][0]["charts"][0]["metric"] == "call2"


def test_wandb_running_runs_do_not_use_local_cache(tmp_path, monkeypatch):
    calls = 0

    def fake_live(url: str, *, samples: int):
        nonlocal calls
        calls += 1
        return {
            "available": True,
            "cached": False,
            "run_path": f"entity/project/run{calls}",
            "samples": samples,
            "groups": [],
        }

    monkeypatch.setattr("expnote.wandb_live.fetch_live_wandb_charts", fake_live)
    cache_dir = tmp_path / "cache"

    first = fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/run1",
        run_id="run1",
        status="running",
        cache_dir=cache_dir,
    )
    second = fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/run1",
        run_id="run1",
        status="running",
        cache_dir=cache_dir,
    )

    assert first["cached"] is False
    assert second["cached"] is False
    assert calls == 2
    assert not cache_dir.exists()


def test_web_wandb_endpoint_returns_live_charts(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/wandb123"}',
            ],
        ).exit_code
        == 0
    )

    def fake_fetch(
        url: str,
        *,
        run_id: str,
        status: str,
        cache_dir: Path,
        samples: int,
        force: bool = False,
    ):
        return {
            "available": True,
            "cached": status == "finished",
            "run_path": "entity/project/wandb123",
            "samples": samples,
            "groups": [{"name": "eval", "charts": []}],
        }

    monkeypatch.setattr("expnote.web.fetch_wandb_charts", fake_fetch)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/wandb"
    )

    response = route.endpoint("wandb123")

    assert response["available"] is True
    assert response["samples"] == 1000
    assert response["cached"] is False
    assert response["groups"][0]["name"] == "eval"


def test_web_wandb_endpoint_cached_only_reports_no_cache(tmp_path):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/wandb123"}',
            ],
        ).exit_code
        == 0
    )
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/wandb"
    )

    response = route.endpoint("wandb123", False, True)

    assert response == {
        "available": False,
        "reason": "no_cache",
        "message": "No cached W&B chart data for this run yet.",
    }


def test_web_wandb_endpoint_cached_only_returns_existing_cache(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/wandb123"}',
                "--status",
                "finished",
            ],
        ).exit_code
        == 0
    )

    def fake_live(url: str, *, samples: int):
        return {
            "available": True,
            "cached": False,
            "run_path": "entity/project/wandb123",
            "samples": samples,
            "groups": [{"name": "eval", "charts": []}],
        }

    monkeypatch.setattr("expnote.wandb_live.fetch_live_wandb_charts", fake_live)
    fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/wandb123",
        run_id="wandb123",
        status="finished",
        cache_dir=tmp_path / ".expnote" / "wandb-cache",
    )

    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/wandb"
    )

    response = route.endpoint("wandb123", False, True)

    assert response["available"] is True
    assert response["cached"] is True
    assert response["groups"][0]["name"] == "eval"


def test_web_wandb_endpoint_cached_only_invalidates_on_wandb_url_change(
    tmp_path, monkeypatch
):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/wandb123"}',
                "--status",
                "finished",
            ],
        ).exit_code
        == 0
    )

    def fake_live(url: str, *, samples: int):
        return {
            "available": True,
            "cached": False,
            "run_path": "entity/project/wandb123",
            "samples": samples,
            "groups": [{"name": "eval", "charts": []}],
        }

    monkeypatch.setattr("expnote.wandb_live.fetch_live_wandb_charts", fake_live)
    fetch_wandb_charts(
        "https://wandb.ai/entity/project/runs/wandb123",
        run_id="wandb123",
        status="finished",
        cache_dir=tmp_path / ".expnote" / "wandb-cache",
    )

    # The run's wandb_url metadata is later corrected to point at a
    # different project (same run_id, different SQL-recorded identity).
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--meta",
                "wandb_url=https://wandb.ai/entity/other-project/runs/wandb123",
            ],
        ).exit_code
        == 0
    )

    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/wandb"
    )

    response = route.endpoint("wandb123", False, True)

    assert response["available"] is False
    assert response["reason"] == "no_cache"


def test_web_wandb_endpoint_returns_api_error(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/wandb123"}',
            ],
        ).exit_code
        == 0
    )

    def fake_fetch(
        url: str,
        *,
        run_id: str,
        status: str,
        cache_dir: Path,
        samples: int,
        force: bool = False,
    ):
        raise WandbLiveError("wandb_api_error", "permission denied")

    monkeypatch.setattr("expnote.web.fetch_wandb_charts", fake_fetch)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/wandb"
    )

    response = route.endpoint("wandb123")

    assert response == {
        "available": False,
        "reason": "wandb_api_error",
        "message": "permission denied",
    }


def test_web_wandb_compare_endpoint_skips_missing_urls(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/wandb/compare"
    )

    response = route.endpoint(["wandb123", "missing"])

    assert response["runs"] == []
    assert response["skipped"][0]["run_id"] == "wandb123"
    assert response["skipped"][0]["reason"] == "missing_wandb_url"
    assert response["errors"][0]["run_id"] == "missing"
    assert response["errors"][0]["reason"] == "run_not_found"


def test_web_wandb_compare_endpoint_returns_successes_and_errors(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/wandb123"}',
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--moc-id",
                "baseline",
                "--topic",
                "CalQL",
                "--run-id",
                "badwandb",
                "--purpose",
                "Bad W&B",
                "--metadata-json",
                '{"wandb_url":"https://wandb.ai/entity/project/runs/badwandb"}',
            ],
        ).exit_code
        == 0
    )

    def fake_fetch(
        url: str,
        *,
        run_id: str,
        status: str,
        cache_dir: Path,
        samples: int,
        force: bool = False,
    ):
        if "badwandb" in url:
            raise WandbLiveError("wandb_api_error", "permission denied")
        return {
            "available": True,
            "cached": False,
            "run_path": "entity/project/wandb123",
            "samples": samples,
            "groups": [{"name": "eval", "charts": [{"metric": "eval/return"}]}],
        }

    monkeypatch.setattr("expnote.web.fetch_wandb_charts", fake_fetch)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/wandb/compare"
    )

    response = route.endpoint(["wandb123", "badwandb"])

    assert response["runs"][0]["id"] == "wandb123"
    assert response["runs"][0]["purpose"] == "Train baseline"
    assert response["runs"][0]["cached"] is False
    assert response["runs"][0]["groups"][0]["name"] == "eval"
    assert response["skipped"] == []
    assert response["errors"][0]["run_id"] == "badwandb"
    assert response["errors"][0]["reason"] == "wandb_api_error"


def test_web_wandb_cache_stats_and_clear(tmp_path):
    state_dir = tmp_path / "state"
    cache_dir = state_dir / "wandb-cache"
    cache_dir.mkdir(parents=True)
    (cache_dir / "one.json").write_text("1234", encoding="utf-8")
    app = create_app(tmp_path, state_dir=state_dir)
    stats_route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/wandb/cache"
        and "GET" in getattr(route, "methods", set())
    )
    clear_route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/wandb/cache"
        and "DELETE" in getattr(route, "methods", set())
    )

    stats = stats_route.endpoint()
    cleared = clear_route.endpoint()

    assert stats == {"files": 1, "bytes": 4}
    assert cleared == {"files": 0, "bytes": 0}
    assert not cache_dir.exists()


def test_web_index_has_wandb_live_chart_controls():
    assert '<script src="/assets/plotly.min.js"></script>' not in _INDEX_HTML
    assert "const PLOTLY_SRC = '/assets/plotly.min.js';" in _INDEX_HTML
    assert "const PLOTLY_LOCALE_SRC = '/assets/plotly-locale-zh-cn.js';" in _INDEX_HTML
    assert '<script src="/assets/plotly-locale-zh-cn.js"></script>' not in _INDEX_HTML
    assert 'data-i18n="runs.wandb.fetch"' in _INDEX_HTML
    assert "Split metrics" not in _INDEX_HTML
    assert "Combine group" not in _INDEX_HTML
    assert 'data-i18n="runs.wandb.compare"' in _INDEX_HTML
    assert 'data-i18n="runs.compare.show"' in _INDEX_HTML
    # Legacy mixed footnote moved to the runs catalog (exact 16e06d4 literal).
    _runs_mixed = (
        Path(__file__).parent.parent
        / "expnote/research/static/i18n-runs-mixed.js"
    ).read_text(encoding="utf-8")
    _runs_en = (
        Path(__file__).parent.parent / "expnote/research/static/i18n-runs-en.js"
    ).read_text(encoding="utf-8")
    assert "* 星标为relation中记录的推荐对比实验" in _runs_mixed
    assert "* 星标为relation中记录的推荐对比实验" not in _runs_en
    assert "[hidden] { display: none !important; }" in _INDEX_HTML
    assert "hidden disabled>" in _INDEX_HTML
    assert "$('wandbCharts').innerHTML = ''" in _INDEX_HTML
    assert "cachedLabel(data.cached)" in _INDEX_HTML or "cachedLabel(" in _INDEX_HTML
    assert 'data-i18n="runs.home.wandbCache"' in _INDEX_HTML
    assert 'data-i18n="runs.home.clearCache"' in _INDEX_HTML
    assert "Plotly.react" in _INDEX_HTML
    assert "Plotly.newPlot" not in _INDEX_HTML or "function renderPlot" in _INDEX_HTML
    assert "/api/wandb/cache" in _INDEX_HTML
    assert "method: 'DELETE'" in _INDEX_HTML
    assert "/api/runs/" in _INDEX_HTML
    assert "/wandb" in _INDEX_HTML
    assert "/api/wandb/compare?" in _INDEX_HTML
    assert "Plotly.newPlot" in _INDEX_HTML
    assert "loadWandbCharts" in _INDEX_HTML
    assert "wandbChartMode" not in _INDEX_HTML
    assert "tensorboardChartMode" not in _INDEX_HTML
    assert "state.wandbChartData = data" in _INDEX_HTML
    assert "state.wandbCompareMode = 'intersection'" in _INDEX_HTML
    assert "toggleWandbChartMode" not in _INDEX_HTML
    assert "toggleTensorboardChartMode" not in _INDEX_HTML
    assert "openWandbCompareModal" in _INDEX_HTML
    assert "toggleWandbCompareMetricMode" in _INDEX_HTML
    assert "comparisonMetrics" in _INDEX_HTML
    assert "colorForRun" in _INDEX_HTML
    assert "renderCombinedMetricCharts" not in _INDEX_HTML
    assert "renderSplitMetricCharts" in _INDEX_HTML
    assert "wandb-chart-grid" in _INDEX_HTML
    assert "modal-backdrop" in _INDEX_HTML
    assert "checkbox" in _INDEX_HTML
    assert 'data-i18n="runs.compare.current"' in _INDEX_HTML
    assert "wandb-chart-card" in _INDEX_HTML
    assert "wandb-chart-title" in _INDEX_HTML
    assert "repeat(auto-fit, minmax(320px, 1fr))" in _INDEX_HTML
    assert "${idPrefix}-chart-split-${groupIndex}-${chartIndex}" in _INDEX_HTML
    assert "wandb-compare-chart-${index}" in _INDEX_HTML
    assert "state.currentRun && state.wandbChartData" in _INDEX_HTML
    assert "wandbLayout(chart.metric, false)" not in _INDEX_HTML


def test_web_index_has_run_and_doc_edit_controls():
    assert "function renderRunEditForm" in _INDEX_HTML
    assert "function saveRunEdit" in _INDEX_HTML
    assert "function renderDocEditForm" in _INDEX_HTML
    assert "function saveDocEdit" in _INDEX_HTML
    assert "method: 'PATCH'" in _INDEX_HTML
    assert "expected_updated_at" in _INDEX_HTML
    assert "runPurpose" in _INDEX_HTML
    assert "runRelation" in _INDEX_HTML
    assert "runResult" in _INDEX_HTML
    assert "runAnalysis" in _INDEX_HTML
    assert "docTitle" in _INDEX_HTML
    assert "docBody" in _INDEX_HTML
    assert 'data-i18n="runs.actions.edit"' in _INDEX_HTML
    assert 'data-i18n="runs.actions.save"' in _INDEX_HTML
    assert 'data-i18n="runs.actions.cancel"' in _INDEX_HTML
    assert 'id="langSwitch"' in _INDEX_HTML
    assert "ExpnoteI18n" in _INDEX_HTML


def test_web_benchmark_endpoints_expose_matrix_data(tmp_path):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--moc-id",
                "baseline",
                "--topic",
                "CalQL",
                "--run-id",
                "finalrun",
                "--status",
                "finished",
                "--result",
                "82% success",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "benchmark",
                "add",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--benchmark-id",
                "offline-rl",
                "--title",
                "Offline RL Benchmark",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "benchmark",
                "task",
                "add",
                "offline-rl",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--title",
                "antmaze",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "benchmark",
                "algo",
                "add",
                "offline-rl",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--title",
                "calql",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            cli_app,
            [
                "benchmark",
                "link",
                "offline-rl",
                "finalrun",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--task",
                "antmaze",
                "--algo",
                "calql",
            ],
        ).exit_code
        == 0
    )

    app = create_app(tmp_path)

    def route(path: str):
        return next(item for item in app.routes if getattr(item, "path", None) == path)

    benchmarks = route("/api/benchmarks").endpoint()
    assert benchmarks[0]["id"] == "offline-rl"

    detail = route("/api/benchmarks/{benchmark_id}").endpoint("offline-rl")
    assert [t["title"] for t in detail["tasks"]] == ["antmaze"]
    assert [a["title"] for a in detail["algos"]] == ["calql"]
    assert len(detail["cells"]) == 1
    cell = detail["cells"][0]
    assert cell["run_id"] == "finalrun"
    assert cell["status"] == "finished"
    assert cell["result"] == "82% success"


def test_web_index_has_benchmark_route_and_matrix_table():
    assert "#/benchmark/" in _INDEX_HTML
    assert "#/benchmarks" in _INDEX_HTML
    assert "function renderBenchmarkMatrix" in _INDEX_HTML
    assert 'table data-table="benchmark-matrix"' in _INDEX_HTML
    assert "All benchmarks" in _INDEX_HTML
    assert "routeApi(seq, '/api/benchmarks')" in _INDEX_HTML
    assert 'data-i18n="runs.home.benchmarks"' in _INDEX_HTML


def test_web_index_has_tensorboard_panel():
    assert "tensorboard-panel" in _INDEX_HTML
    assert "function tensorboardPanel" in _INDEX_HTML
    assert "function renderTensorboardCharts" in _INDEX_HTML
    assert "hasTensorboardDir" in _INDEX_HTML


def test_tensorboard_scalars_group_by_tag_prefix_single_run():
    groups = group_tensorboard_scalars(
        [
            {"run": ".", "tag": "losses/actor_loss", "step": 0, "value": 1.0},
            {"run": ".", "tag": "losses/actor_loss", "step": 1, "value": 0.5},
            {"run": ".", "tag": "q/predicted_q", "step": 0, "value": 2.0},
            {"run": ".", "tag": "q/predicted_q", "step": 1, "value": 1.5},
        ]
    )

    by_name = {group["name"]: group for group in groups}
    assert set(by_name) == {"losses", "q"}
    assert by_name["losses"]["charts"][0]["metric"] == "losses/actor_loss"
    assert by_name["losses"]["charts"][0]["x"] == [0.0, 1.0]
    assert by_name["losses"]["charts"][0]["y"] == [1.0, 0.5]


def test_tensorboard_scalars_disambiguate_multiple_runs():
    groups = group_tensorboard_scalars(
        [
            {"run": "offline", "tag": "losses/actor_loss", "step": 0, "value": 1.0},
            {"run": "offline", "tag": "losses/actor_loss", "step": 1, "value": 0.8},
            {"run": "online", "tag": "losses/actor_loss", "step": 0, "value": 1.2},
            {"run": "online", "tag": "losses/actor_loss", "step": 1, "value": 0.7},
        ]
    )

    metrics = {chart["metric"] for group in groups for chart in group["charts"]}
    assert metrics == {"offline: losses/actor_loss", "online: losses/actor_loss"}


def test_tensorboard_scalars_skip_hparams_and_single_points():
    groups = group_tensorboard_scalars(
        [
            {"run": ".", "tag": "hparam/losses/actor_loss", "step": 0, "value": 1.0},
            {"run": ".", "tag": "hparam/losses/actor_loss", "step": 1, "value": 2.0},
            {"run": ".", "tag": "losses/single_point", "step": 0, "value": 1.0},
            {"run": ".", "tag": "losses/actor_loss", "step": 0, "value": 1.0},
            {"run": ".", "tag": "losses/actor_loss", "step": 1, "value": 0.5},
        ]
    )

    charts = [chart for group in groups for chart in group["charts"]]

    assert charts == [
        {"metric": "losses/actor_loss", "x": [0.0, 1.0], "y": [1.0, 0.5]}
    ]


def test_web_tensorboard_endpoint_reports_missing_dir(tmp_path):
    _workspace(tmp_path)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123")

    assert response == {
        "available": False,
        "reason": "missing_tensorboard_dir",
        "message": "This run does not have metadata.tensorboard_dir.",
    }


def test_web_tensorboard_endpoint_cached_only_reports_no_cache(tmp_path):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"tensorboard_dir":"/logs/wandb123"}',
            ],
        ).exit_code
        == 0
    )
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123", 0, False, True)

    assert response == {
        "available": False,
        "reason": "no_cache",
        "message": "No cached TensorBoard chart data for this run yet.",
    }


def test_web_tensorboard_endpoint_cached_only_returns_existing_cache(
    tmp_path, monkeypatch
):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"tensorboard_dir":"/logs/wandb123"}',
                "--status",
                "finished",
            ],
        ).exit_code
        == 0
    )

    def fake_read(path: str, *, samples: int) -> list[dict]:
        del path, samples
        return [
            {"run": ".", "tag": "loss", "step": 1, "value": 1.0},
            {"run": ".", "tag": "loss", "step": 2, "value": 0.5},
        ]

    monkeypatch.setattr(
        "expnote.tensorboard_live._read_tensorboard_scalars", fake_read
    )
    fetch_tensorboard_charts(
        "/logs/wandb123",
        run_id="wandb123",
        status="finished",
        cache_dir=tmp_path / ".expnote" / "tensorboard-cache",
    )

    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123", 0, False, True)

    assert response["available"] is True
    assert response["cached"] is True
    assert response["groups"][0]["charts"][0]["metric"] == "loss"


def test_web_tensorboard_endpoint_cached_only_invalidates_on_dir_change(
    tmp_path, monkeypatch
):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"tensorboard_dir":"/logs/wandb123"}',
                "--status",
                "finished",
            ],
        ).exit_code
        == 0
    )

    def fake_read(path: str, *, samples: int) -> list[dict]:
        del path, samples
        return [
            {"run": ".", "tag": "loss", "step": 1, "value": 1.0},
            {"run": ".", "tag": "loss", "step": 2, "value": 0.5},
        ]

    monkeypatch.setattr(
        "expnote.tensorboard_live._read_tensorboard_scalars", fake_read
    )
    fetch_tensorboard_charts(
        "/logs/wandb123",
        run_id="wandb123",
        status="finished",
        cache_dir=tmp_path / ".expnote" / "tensorboard-cache",
    )

    # The run's tensorboard_dir metadata is later repointed elsewhere.
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--meta",
                "tensorboard_dir=/logs/wandb123-v2",
            ],
        ).exit_code
        == 0
    )

    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123", 0, False, True)

    assert response["available"] is False
    assert response["reason"] == "no_cache"


def test_tensorboard_force_refresh_ignores_and_overwrites_cache(tmp_path, monkeypatch):
    calls = 0

    def fake_read(path: str, *, samples: int) -> list[dict]:
        del path, samples
        nonlocal calls
        calls += 1
        tag = f"loss{calls}"
        return [
            {"run": ".", "tag": tag, "step": 1, "value": float(calls)},
            {"run": ".", "tag": tag, "step": 2, "value": float(calls) + 1},
        ]

    monkeypatch.setattr(
        "expnote.tensorboard_live._read_tensorboard_scalars", fake_read
    )
    cache_dir = tmp_path / "cache"

    fetch_tensorboard_charts(
        "/logs/run1",
        run_id="run1",
        status="finished",
        cache_dir=cache_dir,
    )
    refreshed = fetch_tensorboard_charts(
        "/logs/run1",
        run_id="run1",
        status="finished",
        cache_dir=cache_dir,
        force=True,
    )

    assert calls == 2
    assert refreshed["cached"] is False
    cached = load_cached_tensorboard_chart(cache_dir, "run1")
    assert cached["groups"][0]["charts"][0]["metric"] == "loss2"


def test_web_tensorboard_endpoint_returns_live_charts(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"tensorboard_dir":"/logs/wandb123"}',
            ],
        ).exit_code
        == 0
    )

    captured: dict[str, object] = {}

    def fake_fetch(
        path: str,
        *,
        samples: int,
        run_id: str | None = None,
        status: str | None = None,
        cache_dir=None,
        force: bool = False,
    ):
        captured["run_id"] = run_id
        return {
            "available": True,
            "source": path,
            "samples": samples,
            "groups": [{"name": "losses", "charts": []}],
        }

    monkeypatch.setattr("expnote.web.fetch_tensorboard_charts", fake_fetch)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123")

    assert response["available"] is True
    assert response["source"] == "/logs/wandb123"
    assert response["samples"] == 0
    assert response["groups"][0]["name"] == "losses"
    assert captured["run_id"] == "wandb123"


def test_web_tensorboard_endpoint_accepts_sample_limit(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"tensorboard_dir":"/logs/wandb123"}',
            ],
        ).exit_code
        == 0
    )

    def fake_fetch(
        path: str,
        *,
        samples: int,
        run_id: str | None = None,
        status: str | None = None,
        cache_dir=None,
        force: bool = False,
    ):
        del run_id
        return {
            "available": True,
            "source": path,
            "samples": samples,
            "groups": [],
        }

    monkeypatch.setattr("expnote.web.fetch_tensorboard_charts", fake_fetch)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123", samples=50000)

    assert response["samples"] == 50000


def test_web_tensorboard_endpoint_returns_read_error(tmp_path, monkeypatch):
    _workspace(tmp_path)
    assert (
        runner.invoke(
            cli_app,
            [
                "run",
                "update",
                "wandb123",
                "--workspace-dir",
                str(tmp_path / ".expnote"),
                "--metadata-json",
                '{"tensorboard_dir":"/logs/wandb123"}',
            ],
        ).exit_code
        == 0
    )

    def fake_fetch(
        path: str,
        *,
        samples: int,
        run_id: str | None = None,
        status: str | None = None,
        cache_dir=None,
        force: bool = False,
    ):
        del samples, run_id
        raise TensorboardLiveError("path_not_found", "no such directory")

    monkeypatch.setattr("expnote.web.fetch_tensorboard_charts", fake_fetch)
    app = create_app(tmp_path)
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/runs/{run_id}/tensorboard"
    )

    response = route.endpoint("wandb123")

    assert response == {
        "available": False,
        "reason": "path_not_found",
        "message": "no such directory",
    }


def test_fetch_tensorboard_charts_reads_real_event_files(tmp_path):
    tb = pytest.importorskip("tensorboard")
    from tensorboard.compat.proto.event_pb2 import Event
    from tensorboard.compat.proto.summary_pb2 import Summary
    from tensorboard.summary.writer.event_file_writer import EventFileWriter

    del tb  # only used to trigger the importorskip

    def write_scalars(logdir: Path, tag: str, points: list[tuple[int, float]]) -> None:
        logdir.mkdir(parents=True, exist_ok=True)
        writer = EventFileWriter(str(logdir))
        for step, value in points:
            summary = Summary(value=[Summary.Value(tag=tag, simple_value=value)])
            writer.add_event(Event(summary=summary, step=step))
        writer.close()

    logdir = tmp_path / "tb-logs"
    write_scalars(logdir, "losses/actor_loss", [(0, 1.0), (1, 0.5)])

    data = fetch_tensorboard_charts(str(logdir), samples=1000)

    assert data["available"] is True
    assert data["groups"] == [
        {
            "name": "losses",
            "charts": [
                {"metric": "losses/actor_loss", "x": [0.0, 1.0], "y": [1.0, 0.5]}
            ],
        }
    ]


def test_fetch_tensorboard_charts_prefers_matching_run_subdirectory(
    tmp_path, monkeypatch
):
    root = tmp_path / "tb-logs"
    child = root / "run123"
    child.mkdir(parents=True)
    captured: dict[str, str] = {}

    def fake_read(path: str, *, samples: int, run_id: str | None = None):
        del samples, run_id
        captured["path"] = path
        return [
            {"run": ".", "tag": "losses/actor_loss", "step": 0, "value": 1.0},
            {"run": ".", "tag": "losses/actor_loss", "step": 1, "value": 0.5},
        ]

    monkeypatch.setattr("expnote.tensorboard_live._read_tensorboard_scalars", fake_read)

    data = fetch_tensorboard_charts(str(root), run_id="run123")

    assert data["source"] == str(child)
    assert captured["path"] == str(child)
    assert data["groups"][0]["charts"][0]["metric"] == "losses/actor_loss"


def test_fetch_tensorboard_charts_falls_back_to_root_without_matching_subdirectory(
    tmp_path, monkeypatch
):
    root = tmp_path / "tb-logs"
    root.mkdir()
    captured: dict[str, str] = {}

    def fake_read(path: str, *, samples: int, run_id: str | None = None):
        del samples, run_id
        captured["path"] = path
        return [
            {"run": ".", "tag": "losses/actor_loss", "step": 0, "value": 1.0},
            {"run": ".", "tag": "losses/actor_loss", "step": 1, "value": 0.5},
        ]

    monkeypatch.setattr("expnote.tensorboard_live._read_tensorboard_scalars", fake_read)

    data = fetch_tensorboard_charts(str(root), run_id="missing")

    assert data["source"] == str(root)
    assert captured["path"] == str(root)


def test_fetch_tensorboard_charts_reports_missing_path(tmp_path):
    with pytest.raises(TensorboardLiveError) as excinfo:
        fetch_tensorboard_charts(str(tmp_path / "missing"), samples=1000)

    assert excinfo.value.reason == "path_not_found"

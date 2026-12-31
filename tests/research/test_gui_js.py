"""Run the GUI modules under Node against a live server (skipped without Node)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from minivault import EV_PAGE, EV_PATH, write
from test_gui import FIXED_NOW, world  # noqa: F401 - fixture
from writekit import run, set_mtime

from expnote.research.web_routes import create_research_app

JS_DIR = Path(__file__).parent / "js"
STATIC = Path(__file__).parents[2] / "expnote/research/static"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not found")


@pytest.fixture
def server(world):  # noqa: F811
    root, proj = world
    # a page still waiting for the user's labels, so the editor renders
    waiting = EV_PAGE.replace("status: labelled", "status: rendered")
    waiting = waiting.replace("labelled_by: user\n", "").replace(
        "| orig | 跌落 |", "| orig |  |"
    )
    write(proj / EV_PATH.replace("演示", "待标注"), waiting)
    write(
        proj / "plans/PLAN-900C--open.md",
        '---\nschema: 3\ntype: plan\nid: PLAN-900C\ntitle: "PLAN-900C"\n'
        "status: draft\n---\n# 开放计划\n",
    )
    write(
        proj / "results/RES--PLAN-900C 判读.md",
        '---\nschema: 3\ntype: result\nid: RES-PLAN-900C\nplan: "[[PLAN-900C--open]]"\n'
        "status: first-read\nevidence: []\ndeviation_impact: weak\n---\n"
        "# RES--PLAN-900C 判读\n\n正文。\n",
    )
    write(
        proj / "plans/PLAN-900E--unlinked.md",
        '---\nschema: 3\ntype: plan\nid: PLAN-900E\ntitle: "PLAN-900E"\n'
        "status: draft\n---\n# 未链接计划\n",
    )
    # PLAN-900C carries the user's request, so closing it meets only the result gate;
    # PLAN-900E has none, so closing it meets the methodology link gate first.
    requested = run(
        "methodology", "plan", "request", "PLAN-900C",
        "--quote", "Please run this plan.", "--agent", "test-model", "--apply",
    )  # fmt: skip
    assert requested["_exit"] == 0, requested
    write(proj / "plans/想法草稿.md", "# 想法草稿\n\n一段想法。\n")
    set_mtime(proj / "plans/想法草稿.md", 3600)
    long_content = "子协议 B 逐位相同：" + "窗口小于 horizon，" * 20 + "结尾"
    register = proj / "ops/偏离登记.md"
    register.write_text(
        register.read_text(encoding="utf-8")
        + f"| D-03 | 2026-10-05 | PLAN-900A S1 | {long_content} | 弱 | 维持 | "
        "[[RES--PLAN-900A 判读]] |\n",
        encoding="utf-8",
    )
    set_mtime(register, 3600)  # outside the quiet window, so the GUI may write it
    app = create_research_app(clock=lambda: FIXED_NOW)
    app.state.research.refresh_interval = 0
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    instance = uvicorn.Server(config)
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not instance.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert instance.started, "server did not start"
    port = instance.servers[0].sockets[0].getsockname()[1]
    yield SimpleNamespace(url=f"http://127.0.0.1:{port}")
    instance.should_exit = True
    thread.join(10)


def test_every_page_renders_without_errors(server):
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "smoke.mjs", server.url, "mockid"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC), "SEARCH_QUERY": "PLAN"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.stdout, done.stderr
    report = json.loads(done.stdout)
    assert report["failures"] == [] and report["problems"] == [], done.stdout[:2000]
    names = {r["name"] for r in report["results"]}
    assert {
        "home",
        "overview",
        "plans",
        "plans-filtered",
        "decisions",
        "todos",
        "search",
        "health",
    } <= names
    assert any(n.startswith("plan PLAN-900A") for n in names)
    assert any(n.startswith("ev ") for n in names)
    assert report["pages"] >= 16
    assert report["checks"] >= 70  # the write-action panels, errors and toasts
    by_name = {r["name"]: r for r in report["results"]}
    # master-detail pages render the selected item in the preview pane
    for name in ("decisions-sel", "ev-sel", "ev-figures", "todos"):
        assert by_name[name]["previews"] == 1, name
    plan = next(r for r in report["results"] if r["name"] == "plan PLAN-900A")
    assert plan["nodes"] > 100 and plan["h1"].startswith("PLAN-900A")


def test_overview_lanes_ready_and_fallback():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "overview_lanes.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_reader_resize():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "reader_resize.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_reader_resize_families():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "reader_resize_families.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_splitter():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "splitter.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_doc_page_shared_layer():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "doc_page.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_shared_choice_controls():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "ui_controls.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_scroll_restore():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "scroll_restore.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_doc_supplements():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "doc_supplements.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_overview_docs_pages():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "overview_docs.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_theme_runtime_preview_escape_hatch_and_contrast():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "theme_runtime.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")


def test_runs_modules_bootstrap_routes_charts_and_editable_page():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "runs_modules.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")


def test_shared_math_pass_and_plain_text_spots():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "shared_math.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")


def test_reading_table_column_budgets_are_csp_safe():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "reading_table.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")


def test_topic_sections_raised_activity_and_batches():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "topic_sections.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")



@pytest.mark.parametrize("script", ["mermaid_view.mjs", "doc_mermaid_anchor.mjs"])
def test_mermaid_panel_interaction_and_sanitization(script):
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("script", ["nav_cache.mjs", "reader_perf.mjs"])
def test_navigation_and_reader_performance_contracts(script):
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_i18n_runtime_and_catalogs():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "i18n.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)
    assert report["ok"] is True


def test_methodology_blueprint_page():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "methodology_blueprint.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.strip().endswith("ok")


def test_doc_editing_switches_and_settings_documents():
    done = subprocess.run(
        ["node", "--import", "./register.mjs", "doc_editing.mjs"],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("ok")


@pytest.mark.parametrize(
    "script", ["settings_page.mjs", "backup_settings.mjs", "writing_rules.mjs"]
)
def test_settings_page_without_a_project_and_the_writing_rules(script):
    done = subprocess.run(
        ["node", "--import", "./register.mjs", script],
        cwd=JS_DIR,
        env={**os.environ, "RESEARCH_STATIC": str(STATIC)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith(("ok", "passed"))

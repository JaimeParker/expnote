"""Sphinx configuration for the expnote documentation."""

import importlib.util
import os
import sys
import tomllib
from pathlib import Path

from sphinx.environment.adapters.toctree import global_toctree_for_doc

metadata_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
with metadata_path.open("rb") as metadata_file:
    metadata = tomllib.load(metadata_file)["project"]

project = metadata["name"]
release = metadata["version"]
root_doc = "index"
extensions = ["myst_parser", "sphinx_copybutton", "sphinx_design"]
templates_path = ["_templates"]
myst_enable_extensions = ["attrs_inline", "colon_fence", "deflist"]
myst_heading_anchors = 3
# Publish the tracked guides and tutorials. Local design notes live under design/.
exclude_patterns = ["_build", "README.md", "design"]
nitpicky = True

# Syntax highlighting: the theme embeds a light and a dark Pygments sheet and
# switches with the theme, so both styles are declared here.
pygments_style = "friendly"
pygments_dark_style = "github-dark"

# Copy button: keep shell prompts out of the clipboard, copy every line.
copybutton_prompt_text = r"\$ |>>> "
copybutton_only_copy_prompt_lines = False
copybutton_remove_prompts = True

html_theme = "pydata_sphinx_theme"
html_static_path = ["_static"]
html_css_files = ["css/expnote.css"]
html_js_files = ["js/demo-embed.js"]
html_title = project
# Sphinx indexes Chinese words with jieba and stems English terms in this mode.
html_search_language = "zh"
html_baseurl = os.environ.get("READTHEDOCS_CANONICAL_URL", "")
html_sidebars = {
    "**": ["expnote-sidebar-header.html", "expnote-sidebar-nav.html"],
}
html_theme_options = {
    "navbar_start": [],
    "navbar_center": [],
    "navbar_end": [],
    "navbar_persistent": [],
    "article_header_start": ["breadcrumbs.html"],
    "secondary_sidebar_items": {"**": ["page-toc"], "index": [], "zh/index": []},
    "github_url": "https://github.com/JaimeParker/expnote",
    "primary_sidebar_end": ["expnote-sidebar-footer.html"],
    "show_nav_level": 2,
    "navigation_depth": 3,
    "collapse_navigation": False,
}
html_show_sourcelink = False

# The Chinese pages are a second, independent root: docs/zh/index.rst is not in
# the English toctree (no :orphan: warning, no English page in the Chinese
# sidebar), so each language renders only its own tree.
chinese_root = "zh/index"
_MISSING = object()


def chinese_sidebar_toctree(app, pagename, context):
    """Render a Chinese page's sidebar from the Chinese root, not the English one."""

    def render_toctree(**kwargs):
        builder = app.builder
        env = builder.env
        collapse = kwargs.pop("collapse", False)
        saved = env.__dict__.get("master_doctree", _MISSING)
        env.__dict__["master_doctree"] = env.get_doctree(chinese_root)
        try:
            node = global_toctree_for_doc(
                env, pagename, builder, collapse=collapse, **kwargs
            )
            return "" if node is None else builder.render_partial(node)["fragment"]
        finally:
            if saved is _MISSING:
                env.__dict__.pop("master_doctree", None)
            else:
                env.__dict__["master_doctree"] = saved

    context["toctree"] = render_toctree


def set_sidebar_context(app, pagename, templatename, context, doctree):
    """Resolve page-level language links before Sphinx renders the sidebar."""
    chinese = pagename.startswith("zh/")
    english_page = pagename.removeprefix("zh/")
    chinese_page = f"zh/{english_page}"
    pages = app.env.found_docs
    context.update(
        sidebar_home=chinese_root if chinese else "index",
        sidebar_english=english_page if english_page in pages else "index",
        sidebar_chinese=chinese_page if chinese_page in pages else chinese_root,
        sidebar_is_chinese=chinese,
        theme_search_bar_text="搜索文档…" if chinese else "Search docs…",
    )
    if chinese:
        context["language"] = "zh-CN"
        chinese_sidebar_toctree(app, pagename, context)


def _export_demo_app(app, exception):
    """Export the static TRPO-to-PPO demo app after a successful HTML build."""
    if exception is not None or getattr(app.builder, "format", None) != "html":
        return
    from sphinx.util.logging import getLogger

    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    exporter_path = Path(__file__).resolve().parent / "scripts" / "export_demo_app.py"
    spec = importlib.util.spec_from_file_location(
        "expnote_demo_exporter", exporter_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load demo exporter from {exporter_path}")
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    out_dir = Path(app.outdir) / "_static" / "demo-app"
    result = exporter.export_demo_app(out_dir, repo_root)
    getLogger(__name__).info(
        "expnote demo export: %s routes, %s media files -> %s",
        result.get("routes"),
        result.get("media"),
        out_dir,
    )


def setup(app):
    app.connect("html-page-context", set_sidebar_context)
    app.connect("build-finished", _export_demo_app)

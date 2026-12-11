"""Bundled JetBrains Mono is served under /research/fonts/ with an allowlist."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from test_gui import make_client

ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = ROOT / "expnote" / "research" / "static"
FONT_DIR = STATIC_DIR / "fonts" / "jetbrains-mono"
CSS_PATH = STATIC_DIR / "research.css"


def _font_faces(css: str) -> list[str]:
    return re.findall(r"@font-face\s*\{(.*?)\}", css, flags=re.S)


def test_jetbrains_mono_fonts_are_served():
    client = make_client()
    katex_font = client.get("/research/katex/fonts/KaTeX_Main-Regular.woff2")
    assert katex_font.status_code == 200

    for name in ("JetBrainsMono-Regular.woff2", "JetBrainsMono-Bold.woff2"):
        response = client.get(f"/research/fonts/jetbrains-mono/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-type"] == "font/woff2"
        assert response.headers["content-security-policy"] == (
            katex_font.headers["content-security-policy"]
        )


def test_font_paths_outside_the_allowlist_are_not_found():
    client = make_client()
    assert client.get("/research/fonts/jetbrains-mono/Nope.woff2").status_code == 404
    assert client.get("/research/fonts/jetbrains-mono/OFL.txt").status_code == 404
    assert (
        client.get("/research/fonts/jetbrains-mono/../../web_routes.py").status_code
        == 404
    )
    assert client.get("/research/fonts/%2e%2e/web_routes.py").status_code == 404
    assert (
        client.get("/research/fonts/jetbrains-mono/%2e%2e%2fweb_routes.py").status_code
        == 404
    )


def test_font_face_urls_point_at_bundled_files_and_ofl_is_present():
    css = CSS_PATH.read_text(encoding="utf-8")
    faces = _font_faces(css)
    assert faces, "no @font-face rules found"
    urls: list[str] = []
    for face in faces:
        urls.extend(re.findall(r"""url\(\s*["']?([^"')]+)["']?\s*\)""", face))
    assert urls, "no url(...) in @font-face rules"
    for url in urls:
        assert url.startswith("/research/fonts/"), url
        bundled = STATIC_DIR / url.removeprefix("/research/")
        assert bundled.is_file(), url
        assert str(bundled).startswith(str(STATIC_DIR / "fonts"))
    assert (FONT_DIR / "OFL.txt").is_file()


def test_jetbrains_mono_font_faces_and_stacks():
    css = CSS_PATH.read_text(encoding="utf-8")
    faces = _font_faces(css)
    jetbrains = [f for f in faces if '"JetBrains Mono"' in f]
    assert len(jetbrains) == 2
    assert any(re.search(r"font-weight:\s*400", f) for f in jetbrains)
    assert any(re.search(r"font-weight:\s*700", f) for f in jetbrains)
    # Weight-specific local names: a plain local("JetBrains Mono") could hand
    # the 700 face the installed Regular.
    assert any(
        'local("JetBrains Mono Regular")' in f
        and 'url("/research/fonts/jetbrains-mono/JetBrainsMono-Regular.woff2")' in f
        and 'format("woff2")' in f
        and "font-display: swap" in f
        and "font-style: normal" in f
        for f in jetbrains
    )
    assert any(
        'local("JetBrains Mono Bold")' in f
        and 'url("/research/fonts/jetbrains-mono/JetBrainsMono-Bold.woff2")' in f
        for f in jetbrains
    )
    assert not any('local("JetBrains Mono")' in f for f in jetbrains)

    def stack(name: str) -> str:
        match = re.search(rf"--{name}:\s*(.*?);", css, flags=re.S)
        assert match, name
        return " ".join(match.group(1).split())

    assert stack("font-body") == (
        '"SF Pro Text", -apple-system, BlinkMacSystemFont, "Source Han Sans SC", '
        '"Segoe UI Variable Text", "Segoe UI", '
        '"PingFang SC", "Microsoft YaHei UI", "Noto Sans CJK SC", '
        "system-ui, sans-serif"
    )
    assert stack("font-mono") == (
        '"JetBrains Mono", ui-monospace, "Cascadia Mono", Consolas, '
        '"SFMono-Regular", Menlo, "Source Han Sans SC", '
        '"Noto Sans Mono CJK SC", "Microsoft YaHei UI", monospace'
    )
    display = stack("font-display")
    assert display.index('"Source Han Sans SC"') < display.index("system-ui")
    assert display.index('"Source Han Sans SC"') < display.index('"PingFang SC"')
    assert display.index('"Source Han Sans SC"') < display.index(
        '"Noto Sans CJK SC"'
    )
    assert display.startswith('"Bahnschrift", "DIN Alternate"')


def test_package_data_includes_bundled_fonts():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    artifacts = data["tool"]["hatch"]["build"]["targets"]["wheel"]["artifacts"]
    assert "expnote/research/static/fonts/**" in artifacts


def test_font_mono_is_never_applied_to_katex_selectors():
    css = CSS_PATH.read_text(encoding="utf-8")
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if "var(--font-mono)" in body:
            assert "katex" not in selector, selector.strip()


def _preset_block(css: str, selector: str) -> str:
    match = re.search(rf"^{re.escape(selector)}\s*\{{(.*?)\}}", css, flags=re.S | re.M)
    assert match, selector
    return match.group(1)


def _preset_stack(block: str, name: str) -> str:
    match = re.search(rf"--{name}:\s*(.*?);", block, flags=re.S)
    assert match, name
    return " ".join(match.group(1).split())


def test_font_preset_rules_have_exact_stacks_and_no_katex():
    css = CSS_PATH.read_text(encoding="utf-8")

    system = _preset_block(css, ':root[data-ui-font="system"]')
    assert _preset_stack(system, "font-body") == (
        'system-ui, -apple-system, "Segoe UI", "Microsoft YaHei UI", '
        '"PingFang SC", "Noto Sans CJK SC", sans-serif'
    )
    assert _preset_stack(system, "font-display") == _preset_stack(system, "font-body")

    source_han = _preset_block(css, ':root[data-ui-font="source-han"]')
    assert _preset_stack(source_han, "font-body") == (
        '"Source Han Sans SC", "Noto Sans CJK SC", "PingFang SC", '
        '"Microsoft YaHei UI", system-ui, sans-serif'
    )
    assert _preset_stack(source_han, "font-display") == _preset_stack(
        source_han, "font-body"
    )

    code_system = _preset_block(css, ':root[data-code-font="system"]')
    assert _preset_stack(code_system, "font-mono") == (
        'ui-monospace, "Cascadia Mono", Consolas, "SFMono-Regular", Menlo, '
        '"Noto Sans Mono CJK SC", "Microsoft YaHei UI", monospace'
    )

    for selector in (
        ':root[data-ui-font="system"]',
        ':root[data-ui-font="source-han"]',
        ':root[data-code-font="system"]',
    ):
        assert "katex" not in selector.lower()
        assert "katex" not in _preset_block(css, selector).lower()


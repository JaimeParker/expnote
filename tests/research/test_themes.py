"""The theme engine: presets, tokens, custom CSS, first-paint injection, recovery."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from expnote.cli import app as cli_app
from expnote.research import appearance, themes
from expnote.research.errors import ResearchError
from expnote.research.web_routes import create_research_app
from expnote.workspace import config_home

STATIC = Path(__file__).parents[2] / "expnote/research/static"
API = "/api/research"


@pytest.fixture
def web():
    app = create_research_app()
    client = TestClient(app, base_url="http://localhost:8765")
    return client, {"X-Expnote-Token": app.state.research.write_token}


def _page(client, query=""):
    response = client.get("/research/" + query)
    assert response.status_code == 200
    return response.text


# ---- tokens ----


@pytest.mark.parametrize(
    "name,value,ok",
    [
        ("accent", "#0e6b66", True),
        ("accent", "#fff", True),
        ("accent", "#0e6b6680", True),
        ("floating-bg", "rgb(28 28 30 / 88%)", True),
        ("floating-bg", "rgba(28, 28, 30, 0.9)", True),
        ("accent", "red", False),
        ("accent", "#12", False),
        ("accent", "url(http://x)", False),
        ("accent", "#fff; background: red", False),
        ("font-body", "Georgia, 'Times New Roman', serif", True),
        ("font-body", "x; } body { display:none", False),
        ("font-body", "url(x)", False),
        ("r-sm", "4px", True),
        ("r-sm", "0.5rem", True),
        ("r-sm", "40px", False),
        ("r-sm", "4", False),
        ("unknown", "#fff", False),
        ("ground", 5, False),
    ],
)
def test_token_values_are_checked_by_type(name, value, ok):
    assert themes.valid_token_value(name, value) is ok


def test_unknown_tokens_and_modes_are_rejected():
    with pytest.raises(ResearchError) as bad:
        themes.normalize_tokens({"light": {"zzz": "#fff", "ink": "nope"}})
    assert bad.value.code == "THEME_INVALID"
    assert set(bad.value.details["tokens"]) == {"light.zzz", "light.ink"}
    with pytest.raises(ResearchError):
        themes.normalize_tokens({"sepia": {}})
    # `--` prefixed names are accepted and stored bare
    assert themes.normalize_tokens({"dark": {"--ink": "#fff"}})["dark"] == {
        "ink": "#fff"
    }


def test_cockpit_preset_equals_research_css_defaults():
    css = (STATIC / "research.css").read_text(encoding="utf-8")
    light = css[css.index("\n:root {") : css.index(':root[data-theme="dark"] {')]
    dark = css[
        css.index(':root[data-theme="dark"] {') : css.index(
            ':root[data-density="compact"]'
        )
    ]
    for mode, block in (("light", light), ("dark", dark)):
        for name, value in themes.COCKPIT[mode].items():
            found = re.search(rf"--{re.escape(name)}: ([^;]+);", block)
            if name == "accent-contrast" and mode == "dark":
                assert found.group(1) == "var(--ground)"
                continue
            if found is None and mode == "dark":
                # inherited from :root: the dark value must equal the light one
                assert value == themes.COCKPIT["light"][name], name
                continue
            assert found, (mode, name)
            assert found.group(1).strip() == value, (mode, name)


def test_themes_css_is_generated_from_the_presets():
    assert (STATIC / "themes.css").read_text(encoding="utf-8") == (
        themes.render_themes_css()
    )
    for name, preset in themes.PRESETS.items():
        for mode in themes.MODES:
            for token, value in preset[mode].items():
                assert themes.valid_token_value(token, value), (name, mode, token)


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    ]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_the_guohua_presets_are_offered_with_labels():
    presets = {entry["id"]: entry for entry in themes.schema_payload()["presets"]}
    assert presets["qinglv"]["label"] == "青绿 qinglv"
    assert presets["qianjiang"]["label"] == "浅绛 qianjiang"
    assert presets["gongbi"]["label"] == "工笔重彩 gongbi"
    assert presets["slate"]["label"] == "slate"
    # 石青 is the qinglv accent.
    assert themes.preset_tokens("qinglv", "light")["accent"] == "#1c5f8c"


@pytest.mark.parametrize("preset", ["qinglv", "qianjiang", "gongbi"])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_guohua_presets_keep_text_and_controls_readable(preset, mode):
    tokens = themes.preset_tokens(preset, mode)
    for surface in ("ground", "panel"):
        assert _contrast(tokens["ink"], tokens[surface]) >= 7, surface
        assert _contrast(tokens["accent"], tokens[surface]) >= 4.5, surface
    assert _contrast(tokens["muted"], tokens["panel"]) >= 4.5
    assert _contrast(tokens["accent-contrast"], tokens["accent"]) >= 4.5
    for status in ("amber", "red", "green", "violet"):
        assert _contrast(tokens[status], tokens["panel"]) >= 3, status


# ---- cockpit stays untouched ----


def test_default_theme_emits_no_overrides(web):
    client, _ = web
    page = _page(client)
    assert 'data-preset="cockpit"' in page
    assert "expnoteTokensCss" not in page and "expnoteCustomCss" not in page
    assert "/research/themes.css" in page
    css = client.get(f"{API}/theme.css")
    assert css.status_code == 200
    assert "{" not in css.text  # a comment only
    custom = client.get(f"{API}/custom.css")
    assert "{" not in custom.text
    data = client.get(f"{API}/theme").json()["data"]
    assert data["config"] == themes.DEFAULT_CONFIG
    assert data["hasOverrides"] is False


def test_first_paint_attributes_follow_the_saved_layout(web):
    client, headers = web
    page = _page(client)
    assert 'data-theme-mode="system"' in page
    assert re.search(r"<html[^>]* data-theme=", page) is None
    layout = {
        "ui_font_size": 15,
        "prose_font_size": 17,
        "density": "compact",
        "theme": "dark",
        "home_layout": "default",
        "ui_font": "system",
        "code_font": "system",
    }
    assert client.post(f"{API}/layout", json=layout, headers=headers).status_code == 200
    page = _page(client)
    html = re.search(r"<html[^>]*>", page).group(0)
    for attribute in (
        'data-theme="dark"',
        'data-theme-mode="dark"',
        'data-density="compact"',
        'data-ui-font="system"',
        'data-code-font="system"',
    ):
        assert attribute in html
    assert "--ui-font-size" not in client.get(f"{API}/theme.css").text
    layout["ui_font_size"] = 18
    client.post(f"{API}/layout", json=layout, headers=headers)
    assert "--ui-font-size: 18px" in client.get(f"{API}/theme.css").text


# ---- saving ----


def test_save_tokens_and_preset_reach_the_page_and_the_stylesheet(web):
    client, headers = web
    body = {
        "preset": "paper",
        "tokens": {
            "light": {"accent": "#112233"},
            "dark": {"accent": "#ddeeff", "panel": "#101010"},
        },
    }
    response = client.post(f"{API}/theme", json=body, headers=headers)
    assert response.status_code == 200, response.text
    saved = response.json()["data"]["config"]
    assert saved["preset"] == "paper"
    assert saved["tokens"]["dark"] == {"accent": "#ddeeff", "panel": "#101010"}
    assert json.loads((config_home() / "theme-config.json").read_text())["preset"] == (
        "paper"
    )
    page = _page(client)
    assert 'data-preset="paper"' in page
    assert re.search(r'id="expnoteTokensCss" rel="stylesheet" href="[^"]+\?v=', page)
    css = client.get(f"{API}/theme.css")
    assert css.headers["content-type"] == "text/css; charset=utf-8"
    assert css.headers["x-content-type-options"] == "nosniff"
    assert css.headers["content-security-policy"] == themes_csp()
    assert css.text.startswith("@layer user-tokens {")
    assert ':root:not([data-theme="dark"]) {\n  --accent: #112233;' in css.text
    assert ':root[data-theme="dark"] {\n  --accent: #ddeeff;' in css.text
    assert ':root[data-theme-mode="system"]:not([data-theme])' in css.text
    # a conditional GET is answered 304
    again = client.get(
        f"{API}/theme.css", headers={"If-None-Match": css.headers["etag"]}
    )
    assert again.status_code == 304


def themes_csp():
    return "default-src 'self'; img-src 'self' data:"


def test_saving_needs_the_token_and_valid_values(web):
    client, headers = web
    url = f"{API}/theme"
    assert client.post(url, json={"preset": "paper"}).status_code == 403
    bad = client.post(url, json={"preset": "neon"}, headers=headers)
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "THEME_INVALID"
    bad = client.post(url, json={"tokens": {"light": {"ink": "red"}}}, headers=headers)
    assert bad.status_code == 422
    assert not (config_home() / "theme-config.json").exists()


def test_export_import_round_trip(web):
    client, headers = web
    body = {"preset": "slate", "tokens": {"light": {"ink": "#010203"}, "dark": {}}}
    client.post(f"{API}/theme", json=body, headers=headers)
    bundle = client.get(f"{API}/theme/export").json()["data"]
    assert bundle["kind"] == "expnote-theme" and bundle["preset"] == "slate"
    client.post(f"{API}/theme/reset", headers=headers)
    assert client.get(f"{API}/theme").json()["data"]["config"]["preset"] == "cockpit"
    preview = client.post(
        f"{API}/theme/import", json={"bundle": bundle}, headers=headers
    ).json()["data"]
    assert preview["config"]["preset"] == "slate"
    assert client.get(f"{API}/theme").json()["data"]["config"]["preset"] == "cockpit"
    applied = client.post(
        f"{API}/theme/import", json={"bundle": bundle, "apply": True}, headers=headers
    )
    assert applied.json()["data"]["config"]["tokens"]["light"] == {"ink": "#010203"}
    broken = {**bundle, "tokens": {"light": {"ink": "javascript:x"}}}
    rejected = client.post(
        f"{API}/theme/import", json={"bundle": broken, "apply": True}, headers=headers
    )
    assert rejected.status_code == 422


# ---- custom css ----


@pytest.mark.parametrize(
    "css,code",
    [
        ('@import url("a.css");', "css_import"),
        ("@\\69mport 'a.css';", "css_import"),
        ("@charset 'utf-8';", "css_charset"),
        ("a { width: expression(alert(1)); }", "css_expression"),
        ("a { background: url(javascript:alert(1)); }", "css_script_url"),
        ("a { background: url(https://evil.test/x.png); }", "css_external_url"),
        ("a { background: url( 'http://evil.test/x.png' ); }", "css_external_url"),
        ("a { background: url(//evil.test/x.png); }", "css_external_url"),
        ("a { -moz-binding: url(x); }", "css_binding"),
        ("a { behavior: url(x.htc); }", "css_behavior"),
        ("a { color: red; } }", "css_unbalanced"),
        ("a { color: red;", "css_unbalanced"),
    ],
)
def test_forbidden_css_is_rejected_with_a_line(css, code):
    with pytest.raises(ResearchError) as error:
        themes.check_css("/* ok */\n" + css)
    assert error.value.code == "THEME_CSS_INVALID"
    first = error.value.details["errors"][0]
    assert first["code"] == code
    assert first["line"] == 2


def test_allowed_css_and_important_is_removed():
    css = (
        "/* @import url(x) in a comment is fine */\n"
        'a::before { content: "see http://x.test"; color: red !important; }\n'
        "b { background: url(data:image/png;base64,AAAA); }\n"
        "i { background: url(/research/fonts/x.woff2); }\n"
    )
    clean, warnings = themes.check_css(css)
    assert "!important" not in clean
    assert warnings == [{"code": "css_important_removed", "count": 1}]
    assert "data:image/png" in clean


def test_css_size_limit():
    with pytest.raises(ResearchError) as error:
        themes.check_css("a{}" + " " * themes.MAX_CSS_BYTES)
    assert error.value.details["errors"][0]["code"] == "css_too_large"
    assert themes.check_css(" " * (themes.MAX_CSS_BYTES - 3) + "a{}")[0]


def test_custom_css_is_saved_wrapped_and_rechecked_when_served(web):
    client, headers = web
    css = ".prose { letter-spacing: .02em !important; }"
    response = client.post(
        f"{API}/theme",
        json={"custom_css": css, "custom_css_enabled": True},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["warnings"][0]["code"] == "css_important_removed"
    page = _page(client)
    assert 'id="expnoteCustomCss"' in page
    served = client.get(f"{API}/custom.css")
    assert served.text.startswith("@layer user-css {")
    assert "letter-spacing: .02em" in served.text and "!important" not in served.text
    # a file edited by hand into something forbidden is not served
    (config_home() / "custom.css").write_text("@import url(x.css);", encoding="utf-8")
    refused = client.get(f"{API}/custom.css").text
    assert "{" not in refused and "THEME_CSS_INVALID" in refused
    # disabling it removes the link and the rules
    client.post(f"{API}/theme", json={"custom_css_enabled": False}, headers=headers)
    assert "expnoteCustomCss" not in _page(client)
    assert "{" not in client.get(f"{API}/custom.css").text


def test_invalid_custom_css_is_not_saved_and_names_the_line(web):
    client, headers = web
    response = client.post(
        f"{API}/theme",
        json={"custom_css": "a { color: red; }\n@import 'x.css';"},
        headers=headers,
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "THEME_CSS_INVALID"
    assert not (config_home() / "custom.css").exists()


# ---- recovery ----


def test_safe_theme_query_drops_saved_theme_and_shows_the_bar(web):
    client, headers = web
    client.post(
        f"{API}/theme",
        json={
            "preset": "paper",
            "tokens": {"light": {"ink": "#000000"}},
            "custom_css": "body { display: none; }",
            "custom_css_enabled": True,
        },
        headers=headers,
    )
    normal = _page(client)
    assert "expnoteCustomCss" in normal and "expnoteTokensCss" in normal
    safe = _page(client, "?safe_theme=1")
    assert "expnoteCustomCss" not in safe and "expnoteTokensCss" not in safe
    assert 'data-preset="cockpit"' in safe
    assert 'id="themeSafeBar"' in safe and "themeSafeReset" in safe
    assert "themeSafeBar" not in normal


def test_reset_over_http_and_cli(web):
    client, headers = web
    client.post(
        f"{API}/theme",
        json={"preset": "slate", "custom_css": "a{}", "custom_css_enabled": True},
        headers=headers,
    )
    assert client.post(f"{API}/theme/reset").status_code == 403
    assert client.post(f"{API}/theme/reset", headers=headers).status_code == 200
    assert client.get(f"{API}/theme").json()["data"]["config"] == themes.DEFAULT_CONFIG

    client.post(f"{API}/theme", json={"preset": "paper"}, headers=headers)
    runner = CliRunner()
    result = runner.invoke(cli_app, ["theme", "reset", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        "custom_css_enabled": False,
        "had_custom_state": True,
        "preset": "cockpit",
        "reset": True,
    }
    assert result.stdout == (
        '{"custom_css_enabled": false, "had_custom_state": true, '
        '"preset": "cockpit", "reset": true}\n'
    )
    assert themes.load_config() == themes.DEFAULT_CONFIG
    assert (config_home() / "custom.css").read_text() == ""
    events = [
        json.loads(line)
        for line in (config_home() / "events.jsonl").read_text().splitlines()
    ]
    assert [event["type"] for event in events][-1] == "theme.reset"
    plain = runner.invoke(cli_app, ["theme", "reset"])
    assert plain.exit_code == 0 and "cockpit" in plain.stdout


def test_damaged_config_files_fall_back_to_cockpit(web):
    client, _ = web
    home = config_home()
    home.mkdir(parents=True)
    (home / "theme-config.json").write_text("{not json", encoding="utf-8")
    (home / "custom.css").write_bytes(b"\xff\xfe")
    assert client.get(f"{API}/theme").json()["data"]["config"] == themes.DEFAULT_CONFIG
    assert "expnoteTokensCss" not in _page(client)


def test_theme_files_are_read_per_request_not_cached(web, monkeypatch, tmp_path):
    client, headers = web
    client.post(f"{API}/theme", json={"preset": "paper"}, headers=headers)
    assert 'data-preset="paper"' in _page(client)
    other = tmp_path / "other-config"
    monkeypatch.setenv("EXPNOTE_CONFIG_HOME", str(other))
    assert 'data-preset="cockpit"' in _page(client)
    assert not (other / "expnote" / "theme-config.json").exists()


def test_static_theme_assets_are_served_with_csp(web):
    client, _ = web
    for name in ("themes.css", "theme-runtime.js"):
        response = client.get(f"/research/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-security-policy"] == themes_csp()
    css = client.get("/research/themes.css").text
    assert "@import" not in css and "url(" not in css and " style=" not in css


def test_css_important_escape_rejected_and_strings_preserved():
    cleaned, warnings = themes.check_css(
        '.note::after { content: "not !important"; color: red !important; }'
    )
    assert 'content: "not !important"' in cleaned
    assert "color: red !important" not in cleaned
    assert warnings == [{"code": "css_important_removed", "count": 1}]
    with pytest.raises(themes.ResearchError) as exc:
        themes.check_css(".x { color: red !\\69 mportant; }")
    assert exc.value.code == "THEME_CSS_INVALID"
    assert exc.value.details["errors"][0]["code"] == "css_important_escaped"


def test_unicode_font_tokens_allowed_and_unsafe_values_rejected(web):
    client, headers = web
    stack = '"思源黑体", "Source Han Sans SC", sans-serif'
    assert themes.valid_token_value("font-body", stack)
    assert themes.valid_token_value("font-display", "思源黑体, 微软雅黑, sans-serif")
    assert not themes.valid_token_value("font-body", '"思源黑体')
    assert not themes.valid_token_value("font-body", '"思源黑体"; color: red')
    assert not themes.valid_token_value("font-body", "思源黑体\n} body {")

    resp = client.post(
        f"{API}/theme",
        json={"tokens": {"light": {"font-body": stack}, "dark": {}}},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    css = client.get(f"{API}/theme.css").text
    assert f"--font-body: {stack};" in css


# ---- review fixes: sanitiser bypasses and cost ----

# `\/` is an escaped slash in CSS, so the `/*` after it is not a comment: the old
# masking hid everything up to the next `*/` from the checks.
BACKSLASH_COMMENT_BYPASS = (
    ".a\\/*{}\n"
    "} @import url(http://e.com/x.css); "
    ".theme-safe-bar{display:none!important;background:url(http://e.com/x.png)} "
    ".z{\n.c*/{}"
)


def test_escaped_slash_does_not_start_a_comment():
    with pytest.raises(ResearchError) as error:
        themes.check_css(BACKSLASH_COMMENT_BYPASS)
    codes = {item["code"] for item in error.value.details["errors"]}
    assert {"css_import", "css_external_url"} <= codes
    # served CSS is re-checked and never carries the payload
    config = {"custom_css_enabled": True}
    served = themes.render_custom_css(config, BACKSLASH_COMMENT_BYPASS)
    assert "@import" not in served and "theme-safe-bar" not in served
    # the same layer-closing `}` without any other forbidden token is still caught
    with pytest.raises(ResearchError) as error:
        themes.check_css(".a\\/*{}\n} .theme-safe-bar{display:none} .z{\n.c*/{}")
    assert error.value.details["errors"][0]["code"] == "css_unbalanced"
    # an escaped slash or brace stays legal CSS and cannot desync the brace count
    assert themes.check_css(".a\\/b{color:red}")[0]
    with pytest.raises(ResearchError):
        themes.check_css(".a\\{ color:red }\n} body{x:y}")


@pytest.mark.parametrize(
    "css",
    [
        'a{background-image:image-set("http://e.com/x.png" 1x)}',
        'a{background-image:-webkit-image-set("//e.com/x.png" 1x)}',
        'a{background-image:src("http://e.com/x.png")}',
        "a{background-image:image-set('https://e.com/x.png' 1x, \"/ok.png\" 2x)}",
        'a{background-image:IMAGE-SET("http://e.com/x.png" 1x)}',
        'a{background-image:\\69mage-set("http://e.com/x.png" 1x)}',
        'a{background-image:image-set(url("http://e.com/x.png") 1x)}',
        'a{background-image:image-set("\\"" "http://e.com/x.png" 1x)}',
        'a{background-image:image-set("ht\\9 tp://e.com/x.png" 1x)}',
        "a{background:url(http://e.com/x.png}",
    ],
)
def test_external_urls_without_url_function_are_rejected(css):
    with pytest.raises(ResearchError) as error:
        themes.check_css(css)
    assert error.value.details["errors"][0]["code"] == "css_external_url"


def test_same_site_and_data_image_urls_in_image_set_are_allowed():
    css = (
        'a{background-image:image-set("/research/x.png" 1x,'
        ' "data:image/png;base64,AA" 2x)}'
        'b{background-image:src("/research/y.png")}'
        'c::before{content:"http://not-a-url.test"}'
    )
    assert themes.check_css(css)[0] == css


@pytest.mark.parametrize(
    "css",
    [
        "url(" * 16000,
        "url('" * 12000,
        "a{}" + "url( " * 12000,
        "a{}" + " " * 65000,
        "a{}" + "! " + " " * 65000 + "x",
        "url(http:" * 7000,
        "}" * 60000,
        "image-set(" * 6000,
    ],
    ids=[
        "url-open", "url-quote", "url-space", "spaces",
        "bang-spaces", "external", "braces", "image-set",
    ],  # fmt: skip
)
def test_check_css_is_linear_on_hostile_input(css):
    import time

    start = time.perf_counter()
    try:
        themes.check_css(css)
    except ResearchError:
        pass
    assert time.perf_counter() - start < 1.0


def test_custom_css_is_not_checked_when_a_page_is_shown(web, monkeypatch):
    client, headers = web
    client.post(
        f"{API}/theme",
        json={"custom_css": "body { color: red; }", "custom_css_enabled": True},
        headers=headers,
    )

    def boom(text):
        raise AssertionError("custom CSS was checked while rendering the shell")

    monkeypatch.setattr(themes, "check_css", boom)
    assert "expnoteCustomCss" in _page(client)
    assert "expnoteCustomCss" not in _page(client, "?safe_theme=1")


def test_check_css_result_is_cached_by_text():
    first = themes.check_css("a { color: red !important; }")
    first[1].append({"mutated": True})
    again = themes.check_css("a { color: red !important; }")
    assert again[1] == [{"code": "css_important_removed", "count": 1}]
    assert themes._check_css_cached.cache_info().hits >= 1


@pytest.mark.parametrize(
    "value,ok",
    [
        ("'\"' \"x", False),
        ("\"x", False),
        ("'x", False),
        ("x\"", False),
        ('"Foo\'s Sans", serif', True),
        ("'A \"B\"', serif", True),
        ('"a" "b', False),
        ("Georgia, 'Times New Roman', serif", True),
        ("思源黑体, sans-serif", True),
    ],
)
def test_font_values_close_their_quoted_strings(value, ok):
    assert themes.valid_token_value("font-body", value) is ok


# ---- one font system: Typography picks, "Theme default" keeps the theme's fonts ----


def test_a_typography_choice_stands_above_theme_tokens_and_theme_default_does_not():
    css = (STATIC / "research.css").read_text(encoding="utf-8")
    order = re.search(r"^@layer ([^{;]+);", css, re.M).group(1).split(", ")
    assert order.index("user-tokens") < order.index("typography")
    assert order.index("typography") < order.index("user-css")
    layer = css[css.index("\n@layer typography {") :]
    layer = layer[: layer.index("\n}\n}") + 4]
    for selector in (
        ':root[data-ui-font="system"]',
        ':root[data-ui-font="source-han"]',
        ':root[data-code-font="system"]',
    ):
        assert selector in layer and css.count(selector + " {") == 1
    # Theme default (the stored defaults) has no rule of its own: the built-in
    # stacks, a preset's fonts and an older theme's font tokens show through.
    assert appearance.DEFAULTS["ui_font"] == "default"
    assert appearance.DEFAULTS["code_font"] == "jetbrains"
    assert 'data-ui-font="default"' not in css
    assert 'data-code-font="jetbrains"' not in css


def test_an_older_theme_file_with_font_tokens_still_loads_and_applies():
    config_home().mkdir(parents=True, exist_ok=True)
    (config_home() / themes.THEME_FILE).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "preset": "paper",
                "tokens": {"light": {"font-body": '"Old Face", serif'}, "dark": {}},
                "custom_css_enabled": False,
            }
        ),
        encoding="utf-8",
    )
    config = themes.load_config()
    assert config["preset"] == "paper"
    assert config["tokens"]["light"] == {"font-body": '"Old Face", serif'}
    assert '--font-body: "Old Face", serif;' in themes.render_theme_css(config)

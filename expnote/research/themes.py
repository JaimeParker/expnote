"""The GUI theme engine: presets, validated tokens and the user's own CSS.

State lives next to `research-layout.toml` in `config_home()`:

* `theme-config.json`: `{schema_version, preset, tokens: {light, dark},
  custom_css_enabled}`; written atomically.
* `custom.css`: the user's hand-written override (at most 64 KB), written
  atomically.

Everything is read at request time (never at import, never cached across
requests), so the test sandbox's `config_home()` guard keeps holding.

The default look is the `cockpit` preset: when it is selected with no tokens, the
server emits no theme rules at all, so the pages render exactly as `research.css`.
Presets other than `cockpit` are static rules in `themes.css`, generated from
`PRESETS` here (`render_themes_css`), so Python and CSS cannot drift. Saved tokens
become `/api/research/theme.css` (cascade layer `user-tokens`); custom CSS is
checked on save and again when served, wrapped in `@layer user-css`.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import uuid

from expnote.db import now_iso
from expnote.research import appearance
from expnote.research.errors import ResearchError
from expnote.research.layout import atomic_bytes
from expnote.workspace import config_home

THEME_FILE = "theme-config.json"
CUSTOM_CSS_FILE = "custom.css"
EVENTS_FILE = "events.jsonl"
SCHEMA_VERSION = 1
BUNDLE_KIND = "expnote-theme"
MAX_CSS_BYTES = 64 * 1024
DEFAULT_PRESET = "cockpit"
MODES = ("light", "dark")

# ---- token schema ------------------------------------------------

COLOR, FONT, LENGTH = "color", "font", "length"
TOKEN_GROUPS = (
    ("surface", COLOR, ("ground", "panel", "rule", "media-bg")),
    ("text", COLOR, ("ink", "muted", "accent", "accent-contrast")),
    (
        "status",
        COLOR,
        (
            "green",
            "amber",
            "red",
            "violet",
            "lane-0",
            "lane-1",
            "lane-2",
            "lane-3",
            "lane-4",
            "lane-5",
            "lane-6",
            "lane-7",
        ),
    ),  # fmt: skip
    (
        "annotation",
        COLOR,
        (
            "ann-hl-open",
            "ann-hl-draft",
            "ann-hl-active",
            "ann-hl-pulse",
            "ann-hl-ink",
            "floating-bg",
            "floating-ink",
            "floating-border",
            "floating-bg-hover",
            "floating-ink-hover",
            "floating-border-hover",
        ),
    ),  # fmt: skip
    ("font", FONT, ("font-body", "font-display", "font-mono")),
    ("shape", LENGTH, ("r-sm", "r-md")),
)
TOKENS = {name: kind for _, kind, names in TOKEN_GROUPS for name in names}

HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
FUNC_COLOR = re.compile(
    r"rgba?\(\s*\d{1,3}(?:\.\d+)?%?(?:\s*,\s*|\s+)\d{1,3}(?:\.\d+)?%?"
    r"(?:\s*,\s*|\s+)\d{1,3}(?:\.\d+)?%?(?:\s*[,/]\s*\d{1,3}(?:\.\d+)?%?)?\s*\)"
)
# Outside quotes only name characters; a quoted string must close.
FONT_VALUE = re.compile(r"""(?:[\w ,.-]|"[\w ,'.-]*"|'[\w ,".-]*')+""")
LENGTH_VALUE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)(?:px|rem)")


def valid_token_value(name: str, value: object) -> bool:
    kind = TOKENS.get(name)
    if kind is None or not isinstance(value, str):
        return False
    value = value.strip()
    if kind == COLOR:
        return bool(HEX_COLOR.fullmatch(value) or FUNC_COLOR.fullmatch(value))
    if kind == FONT:
        return (
            len(value) <= 240
            and bool(FONT_VALUE.fullmatch(value))
            and "url" not in value.lower()
        )
    if kind == LENGTH:
        match = LENGTH_VALUE.fullmatch(value)
        return bool(match) and float(match.group(1)) <= 24
    return False


# ---- presets -----------------------------------------------------

CORE = (
    "ground", "panel", "rule", "ink", "muted", "accent", "accent-contrast",
    "amber", "red", "green", "violet",
    "lane-0", "lane-1", "lane-2", "lane-3", "lane-4", "lane-5", "lane-6", "lane-7",
)  # fmt: skip


def _colors(*values: str) -> dict[str, str]:
    assert len(values) == len(CORE)
    return dict(zip(CORE, values, strict=True))


# `cockpit` holds the real defaults of research.css (a test keeps them equal), so a
# token's default under any preset is `preset value, else cockpit value`.
COCKPIT = {
    "light": {
        **_colors(
            "#e9edeb", "#f8faf9", "#cbd3d0", "#1d2928", "#5b6866", "#0e6b66", "#fff",
            "#a86412", "#b23a30", "#2f7a43", "#8a4fa3",
            "#0e6b66", "#3d5ba9", "#8a4fa3", "#b0592a",
            "#4c7f2b", "#a23b5e", "#2a7f9e", "#7a6a2e",
        ),
        "media-bg": "#fff",
        "ann-hl-open": "#eadba8", "ann-hl-draft": "#c4dfed",
        "ann-hl-active": "#f3ce68", "ann-hl-pulse": "#f1a95a", "ann-hl-ink": "#171717",
        "floating-bg": "rgb(28 28 30 / 88%)",
        "floating-ink": "#f5f5f7",
        "floating-border": "rgb(255 255 255 / 14%)",
        "floating-bg-hover": "rgb(42 42 46 / 94%)",
        "floating-ink-hover": "#fff",
        "floating-border-hover": "rgb(255 255 255 / 22%)",
        "r-sm": "4px", "r-md": "8px",
    },
    "dark": {
        **_colors(
            "#111816", "#18211f", "#2c3835", "#dce5e2", "#94a39f", "#56c2b8", "#111816",
            "#e0a04f", "#f0877d", "#6fc68a", "#c69bdb",
            "#56c2b8", "#8fa8e8", "#c69bdb", "#e5946a",
            "#93c06a", "#e58aa8", "#6cc0de", "#cdbb6b",
        ),
        "media-bg": "#fff",
        "ann-hl-open": "#eadba8", "ann-hl-draft": "#c4dfed",
        "ann-hl-active": "#f3ce68", "ann-hl-pulse": "#f1a95a", "ann-hl-ink": "#171717",
        "floating-bg": "rgb(54 54 58 / 90%)",
        "floating-ink": "#f5f5f7",
        "floating-border": "rgb(255 255 255 / 18%)",
        "floating-bg-hover": "rgb(68 68 74 / 95%)",
        "floating-ink-hover": "#fff",
        "floating-border-hover": "rgb(255 255 255 / 26%)",
        "r-sm": "4px", "r-md": "8px",
    },
}  # fmt: skip

PRESETS = {
    "cockpit": {"label": "cockpit", "light": {}, "dark": {}},
    "paper": {
        "label": "paper",
        "light": _colors(
            "#ece6d8", "#faf6ec", "#d3c9b0", "#2a2620", "#6b6455", "#9a3412", "#fff",
            "#a86412", "#b23a30", "#3d7a3a", "#7c4a8a",
            "#9a3412", "#3d5a80", "#7c4a8a", "#b0592a",
            "#55782f", "#a23b5e", "#2a7f9e", "#7a6a2e",
        ),
        "dark": _colors(
            "#1d1a15", "#26221b", "#3a3428", "#ebe3d1", "#a39a85", "#e08b5f", "#1d1a15",
            "#e0a04f", "#f0877d", "#8fc27a", "#c69bdb",
            "#e08b5f", "#8fa8e8", "#c69bdb", "#e5946a",
            "#93c06a", "#e58aa8", "#6cc0de", "#cdbb6b",
        ),
    },
    "slate": {
        "label": "slate",
        "light": _colors(
            "#e5e9ee", "#f6f8fa", "#c5ccd6", "#1c2430", "#586271", "#2f5fb3", "#fff",
            "#a86412", "#b23a30", "#2f7a43", "#7a4fa3",
            "#2f5fb3", "#0e6b66", "#7a4fa3", "#b0592a",
            "#4c7f2b", "#a23b5e", "#2a7f9e", "#7a6a2e",
        ),
        "dark": _colors(
            "#0f141b", "#161d27", "#283241", "#dbe3ee", "#8d9bb0", "#6ea0ec", "#0f141b",
            "#e0a04f", "#f0877d", "#6fc68a", "#c69bdb",
            "#6ea0ec", "#56c2b8", "#c69bdb", "#e5946a",
            "#93c06a", "#e58aa8", "#6cc0de", "#cdbb6b",
        ),
    },
    "high-contrast": {
        "label": "high-contrast",
        "light": _colors(
            "#ffffff", "#ffffff", "#000000", "#000000", "#2b2b2b", "#0000cc", "#ffffff",
            "#7a4300", "#a00000", "#005a1e", "#5b0f8f",
            "#0000cc", "#7a4300", "#5b0f8f", "#a00000",
            "#005a1e", "#8a0050", "#005a7a", "#555500",
        ),
        "dark": _colors(
            "#000000", "#000000", "#ffffff", "#ffffff", "#d6d6d6", "#ffd500", "#000000",
            "#ffb000", "#ff7b72", "#5fe38a", "#e0a8ff",
            "#ffd500", "#7fb2ff", "#e0a8ff", "#ff9f66",
            "#5fe38a", "#ff8fb8", "#66d9ff", "#e6e66b",
        ),
    },
    # Blue-green landscape painting (qinglv shanshui): azurite-blue accent,
    # malachite-green for done, on aged silk; night is dark ink-indigo.
    "qinglv": {
        "label": "青绿 qinglv",
        "light": _colors(
            "#e6e0c9", "#f5f1e1", "#c9c0a0", "#1b2a2c", "#546460", "#1c5f8c", "#fbf8ec",
            "#9a6410", "#b3372a", "#2a7656", "#6c4f87",
            "#1c5f8c", "#2f8a64", "#a96b38", "#b3372a",
            "#9d8a0c", "#c0587a", "#7b4d94", "#5d6f6a",
        ),
        "dark": _colors(
            "#0e1a21", "#15262e", "#2a414b", "#e2e9d9", "#92a8a4", "#7cb4e2", "#0e1a21",
            "#e2b24c", "#ee8a76", "#6fcf9e", "#b99ad8",
            "#7cb4e2", "#6fcf9e", "#c98a52", "#ee7f6c",
            "#e6cc5e", "#e48eb0", "#a98ee0", "#b5c4bc",
        ),
    },
    # Light-russet landscape painting (qianjiang shanshui): ink with an ochre
    # wash and indigo, on cool rice paper; night is ink black.
    "qianjiang": {
        "label": "浅绛 qianjiang",
        "light": _colors(
            "#e4e3da", "#f5f4ec", "#c9c7b8", "#232629", "#62665f", "#75503c", "#fbf8ef",
            "#9a6a12", "#c2342a", "#46764e", "#76588a",
            "#75503c", "#3a6a92", "#a8801f", "#4f7d46",
            "#b04a68", "#3d3935", "#76588a", "#cf6a3a",
        ),
        "dark": _colors(
            "#151617", "#1e1f20", "#36383a", "#e6e2d6", "#9b9d94", "#d89a82", "#171512",
            "#e0b050", "#f2665c", "#86c08a", "#c09ad8",
            "#d89a82", "#7fb0dc", "#dcb448", "#8cc27a",
            "#e07e9c", "#b9b1a2", "#b98ee0", "#4fb4b8",
        ),
    },
    # Heavy-colour fine-brush painting (gongbi): carmine accent on aged silk;
    # night is deep-indigo paper with gold (gold-on-indigo sutras).
    # The default open-annotation yellow vanishes on silk, so it takes a pale carmine.
    "gongbi": {
        "label": "工笔重彩 gongbi",
        "light": _colors(
            "#e1d2a9", "#f2e8cc", "#bfa974", "#2a2016", "#65573e", "#962c4a", "#fbf3dc",
            "#8f620c", "#c03a22", "#2b7050", "#6a4a86",
            "#962c4a", "#2f8660", "#1f5f8c", "#9c7512",
            "#cf5a28", "#7a4a26", "#6a52a8", "#4f6b66",
        ) | {"ann-hl-open": "#efc4c0"},
        "dark": _colors(
            "#111a30", "#19243f", "#35415f", "#efe6cf", "#a9aebd", "#dcc27e", "#111a30",
            "#ec9a3c", "#f08a74", "#70cc9c", "#b9a0e0",
            "#dcc27e", "#70cc9c", "#7cb4e2", "#f08a74",
            "#e4789a", "#b5814c", "#a58ae6", "#a8c4bc",
        ),
    },
}  # fmt: skip
DEFAULT_CONFIG = {
    "schema_version": SCHEMA_VERSION,
    "preset": DEFAULT_PRESET,
    "tokens": {"light": {}, "dark": {}},
    "custom_css_enabled": False,
}


def preset_tokens(preset: str, mode: str) -> dict[str, str]:
    """Every token value a preset shows in `mode` (cockpit values fill the gaps)."""
    return {**COCKPIT[mode], **PRESETS[preset][mode]}


def render_themes_css() -> str:
    """The static `themes.css`: the non-default presets in cascade layer `presets`."""
    out = [
        "/* Generated by themes.render_themes_css(); do not edit.",
        "   The `cockpit` look is research.css itself and has no rules here. */",
        "@layer presets {",
    ]
    for name, preset in PRESETS.items():
        if name == DEFAULT_PRESET:
            continue
        light = _declarations(preset["light"])
        dark = _declarations(preset["dark"])
        out.append(f':root[data-preset="{name}"] {{\n{light}}}')
        out.append(f':root[data-preset="{name}"][data-theme="dark"] {{\n{dark}}}')
        out.append(
            "@media (prefers-color-scheme: dark) {\n"
            f':root[data-preset="{name}"][data-theme-mode="system"]'
            f":not([data-theme]) {{\n{dark}}}\n}}"
        )
    out.append("}")
    out.append(_GUARD_CSS)
    return "\n".join(out) + "\n"


_GUARD_CSS = """\
/* Safe mode: the server drops the saved theme and shows this bar. */
@layer chrome-guard {
.theme-safe-bar {
  position: sticky; top: 0; z-index: 100; display: flex; flex-wrap: wrap;
  align-items: center; gap: 8px 14px; padding: 8px var(--gut, 24px);
  background: #fff3cd; color: #3b2b00; border-bottom: 2px solid #8a6100;
  font: 600 .9rem/1.4 system-ui, sans-serif;
}
.theme-safe-bar a, .theme-safe-bar button { color: inherit; font: inherit; }
.theme-safe-bar[hidden] { display: none; }
}"""


def _declarations(tokens: dict[str, str]) -> str:
    return "".join(f"  --{name}: {tokens[name]};\n" for name in tokens)


# ---- storage -----------------------------------------------------


def _config_error(message: str, **details) -> ResearchError:
    return ResearchError("THEME_INVALID", message, exit_code=2, details=details or None)


def normalize_tokens(raw: object) -> dict[str, dict[str, str]]:
    """Validated `{light: {...}, dark: {...}}`; raises THEME_INVALID with the names."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict) or set(raw) - set(MODES):
        raise _config_error("tokens must be an object with `light` and `dark`.")
    result: dict[str, dict[str, str]] = {"light": {}, "dark": {}}
    bad: list[str] = []
    for mode in MODES:
        values = raw.get(mode) or {}
        if not isinstance(values, dict):
            raise _config_error(f"tokens.{mode} must be an object.")
        for name in sorted(values):
            key = name.removeprefix("--") if isinstance(name, str) else name
            value = values[name]
            if not valid_token_value(key, value):
                bad.append(f"{mode}.{name}")
                continue
            result[mode][key] = value.strip()
    if bad:
        raise _config_error(
            "Unknown token or invalid value: " + ", ".join(bad), tokens=bad
        )
    return result


def normalize_config(raw: object) -> dict:
    """A validated config from untrusted JSON (a saved file or an import)."""
    if not isinstance(raw, dict):
        raise _config_error("The theme must be a JSON object.")
    version = raw.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise _config_error(f"Unsupported theme schema_version: {version!r}.")
    preset = raw.get("preset", DEFAULT_PRESET)
    if preset not in PRESETS:
        raise _config_error(f"Unknown preset: {preset!r}.", presets=sorted(PRESETS))
    enabled = raw.get("custom_css_enabled", False)
    if not isinstance(enabled, bool):
        raise _config_error("custom_css_enabled must be true or false.")
    return {
        "schema_version": SCHEMA_VERSION,
        "preset": preset,
        "tokens": normalize_tokens(raw.get("tokens")),
        "custom_css_enabled": enabled,
    }


def _read(name: str) -> bytes | None:
    try:
        return (config_home() / name).read_bytes()
    except (FileNotFoundError, IsADirectoryError):
        return None
    except OSError:
        return None


def load_config() -> dict:
    """The saved config; a missing or damaged file means the cockpit defaults."""
    data = _read(THEME_FILE)
    if data is None:
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        return normalize_config(json.loads(data.decode("utf-8")))
    except (UnicodeDecodeError, ValueError, ResearchError):
        return json.loads(json.dumps(DEFAULT_CONFIG))


def load_custom_css() -> str:
    data = _read(CUSTOM_CSS_FILE)
    if data is None:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def _write(name: str, data: bytes) -> None:
    try:
        atomic_bytes(config_home() / name, data)
    except OSError as error:
        raise ResearchError(
            "THEME_SAVE_FAILED",
            f"Could not save {name}: {error.strerror or error}",
            exit_code=6,
        ) from error


def save_config(config: dict, custom_css: str | None = None) -> dict:
    """Validate and store the config (and the custom CSS when given)."""
    clean = normalize_config(config)
    if custom_css is not None:
        sanitized, _ = check_css(custom_css)
        _write(CUSTOM_CSS_FILE, sanitized.encode("utf-8"))
    _write(THEME_FILE, (json.dumps(clean, indent=2, sort_keys=True) + "\n").encode())
    return clean


def _audit(event_type: str, payload: dict) -> None:
    """One audit line in `config_home()/events.jsonl` (best effort)."""
    record = {
        "id": uuid.uuid4().hex,
        "type": event_type,
        "ts": now_iso(),
        "payload": payload,
    }
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    try:
        path = config_home() / EVENTS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as events:
            events.write(line)
    except OSError:
        pass


def reset_theme() -> dict:
    """The recovery path: cockpit, no tokens, custom CSS off (and emptied)."""
    had_state = _read(THEME_FILE) is not None or bool(_read(CUSTOM_CSS_FILE))
    default = json.dumps(DEFAULT_CONFIG, indent=2, sort_keys=True) + "\n"
    _write(THEME_FILE, default.encode())
    _write(CUSTOM_CSS_FILE, b"")
    result = {
        "preset": DEFAULT_PRESET,
        "custom_css_enabled": False,
        "reset": True,
        "had_custom_state": had_state,
    }
    _audit("theme.reset", result)
    return result


# ---- custom CSS check --------------------------------------------

_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?|\\(.)", re.S)
FORBIDDEN = (
    ("@import", "css_import", "`@import` is not allowed."),
    ("@charset", "css_charset", "`@charset` is not allowed."),
    ("@namespace", "css_namespace", "`@namespace` is not allowed."),
    ("expression(", "css_expression", "`expression()` is not allowed."),
    ("javascript:", "css_script_url", "`javascript:` URLs are not allowed."),
    ("vbscript:", "css_script_url", "`vbscript:` URLs are not allowed."),
    ("-moz-binding", "css_binding", "`-moz-binding` is not allowed."),
    ("behavior:", "css_behavior", "`behavior` is not allowed."),
    ("</style", "css_markup", "Markup is not allowed in CSS."),
)
# `(?<!\s)` keeps the leading `\s*` from being retried at every space of a run.
IMPORTANT = re.compile(r"(?<!\s)\s*!\s*important", re.I)
# Functions whose arguments are fetched: a bare string there is a URL.
URL_FUNCTIONS = {"url", "src", "image-set", "-webkit-image-set"}
MAX_ERRORS = 20
_CSS_TOKEN = re.compile(
    r"""(?P<ws>\s+)
    |(?P<str>"(?:[^"\\\n]|\\.)*"?|'(?:[^'\\\n]|\\.)*'?)
    |(?P<ident>(?:[\w\-]|[^\x00-\x7f]|\\(?:[0-9a-fA-F]{1,6}[ \t\r\n\f]?|.))+)
    |(?P<other>.)""",
    re.X | re.S,
)
_URL_PAD = "".join(map(chr, range(33)))  # URL parsers trim C0 controls and space
_EXTERNAL = re.compile(r"(?:[a-z][a-z0-9+.-]*:|[/\\]{2})")


def _unescape(text: str) -> str:
    def decode(match):
        if match.group(1):
            point = int(match.group(1), 16)
            return chr(point) if 0 < point < 0x110000 else "�"
        return match.group(2)

    return _ESCAPE.sub(decode, text)


def _mask(text: str) -> tuple[str, str]:
    """`(no_comments, no_comments_or_strings)`: same length as `text`, newlines kept.

    Comments and (in the second) string contents become spaces, so what is left is
    what a CSS parser sees as code. A string is not closed by a newline.
    """
    plain, code = list(text), list(text)
    i, n = 0, len(text)

    def blank(chars, start, end):
        for k in range(start, end):
            if text[k] != "\n":
                chars[k] = " "

    while i < n:
        ch = text[i]
        if ch == "/" and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            blank(plain, i, end)
            blank(code, i, end)
            i = end
        elif ch == "\\":
            # An escaped character: `\/*` is not a comment and `\"` opens no string.
            if text.startswith(("{", "}"), i + 1):
                blank(code, i, i + 2)
            i += 2
        elif ch in "\"'":
            j = i + 1
            while j < n and text[j] != ch and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            blank(code, i + 1, j - 1)
            i = j
        else:
            i += 1
    return "".join(plain), "".join(code)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _is_external(target: str) -> bool:
    """True for a URL that leaves the site (scheme or `//host`)."""
    target = re.sub(r"[\t\n\r]", "", target).strip(_URL_PAD).lower()
    return bool(_EXTERNAL.match(target)) and not target.startswith("data:image/")


def _external_urls(plain: str) -> list[int]:
    """Offsets of external URLs in `url()`, `src()` and `image-set()` (one linear pass).

    `plain` has no comments. It is tokenised the way CSS is (strings, escaped names),
    so a quoted string anywhere inside those functions is checked like a `url()`.
    """
    found: list[int] = []
    stack: list[bool] = []  # one entry per open `(`: does it fetch its strings?
    fetching = 0
    pos, n = 0, len(plain)
    while pos < n and len(found) < MAX_ERRORS:
        match = _CSS_TOKEN.match(plain, pos)
        kind, end = match.lastgroup, match.end()
        if kind == "str":
            if fetching and _is_external(_unescape(plain[pos + 1 : end]).rstrip("\"'")):
                found.append(pos)
        elif kind == "ident" and plain.startswith("(", end):
            name = _unescape(plain[pos:end]).lower()
            stack.append(name in URL_FUNCTIONS)
            fetching += stack[-1]
            end += 1
            if name == "url":  # an unquoted `url(...)` runs to the next `)`
                start = end
                while start < n and plain[start] in " \t\n\r\f":
                    start += 1
                if start < n and plain[start] not in "\"'":
                    close = plain.find(")", start)
                    close = n if close == -1 else close
                    if _is_external(_unescape(plain[start:close])):
                        found.append(pos)
                    end = close
        elif kind == "other" and plain[pos] == "(":
            stack.append(False)
        elif kind == "other" and plain[pos] == ")" and stack:
            fetching -= stack.pop()
        pos = end
    return found


def check_css(text: str) -> tuple[str, list[dict]]:
    """Check user CSS: `(css to store and serve, warnings)`, or THEME_CSS_INVALID.

    Rejected: more than 64 KB, `@import`/`@charset`/`@namespace`, `expression()`,
    script URLs, `-moz-binding`, `behavior`, external URLs (`url()`, `src()`,
    `image-set()`, also scheme-less `//host`), unbalanced braces. Comments are
    ignored; CSS escapes are decoded first, so `\\69 mport` is caught. `!important`
    is removed (with a warning): an important rule in an early layer would otherwise
    beat the safe-mode guard layer. The scan is linear and the result is cached by text.
    """
    if not isinstance(text, str):
        raise _css_error(
            [{"line": 1, "code": "css_type", "message": "CSS must be text."}]
        )
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    if len(text.encode("utf-8")) > MAX_CSS_BYTES:
        raise _css_error(
            [
                {
                    "line": 1,
                    "code": "css_too_large",
                    "message": f"Custom CSS may be at most {MAX_CSS_BYTES // 1024} KB.",
                }
            ]
        )
    stripped, warnings, errors = _check_css_cached(text)
    if errors:
        raise _css_error([dict(error) for error in errors])
    return stripped, [dict(warning) for warning in warnings]


@functools.lru_cache(maxsize=16)
def _check_css_cached(text: str) -> tuple[str, tuple[dict, ...], tuple[dict, ...]]:
    errors: list[dict] = []
    plain, code = _mask(text)
    view = _unescape(plain).lower()
    for needle, name, message in FORBIDDEN:
        at = view.find(needle)
        if at != -1:
            errors.append(
                {"line": _line_of(view, at), "code": name, "message": message}
            )
    for at in _external_urls(plain):
        errors.append(
            {
                "line": _line_of(plain, at),
                "code": "css_external_url",
                "message": "Only same-site and data:image URLs work.",
            }
        )
    depth = 0
    for at, ch in enumerate(code):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                errors.append(
                    {
                        "line": _line_of(code, at),
                        "code": "css_unbalanced",
                        "message": "A `}` closes nothing.",
                    }
                )
                depth = 0
                if len(errors) >= MAX_ERRORS:
                    break
    else:
        if depth:
            errors.append(
                {
                    "line": _line_of(code, len(code)),
                    "code": "css_unbalanced",
                    "message": "A `{` is never closed.",
                }
            )
    if errors:
        errors.sort(key=lambda error: error["line"])
        return "", (), tuple(errors)
    # Strip `!important` only outside comments/strings, and reject CSS-escaped forms
    # such as `!\69 mportant` so nothing in `user-css` can beat `chrome-guard`.
    parts: list[str] = []
    pos = 0
    count = 0
    for match in IMPORTANT.finditer(code):
        parts.append(text[pos : match.start()])
        pos = match.end()
        count += 1
    parts.append(text[pos:])
    stripped = "".join(parts)
    remaining_code = _unescape(_mask(stripped)[1])
    escaped_imp = IMPORTANT.search(remaining_code)
    if escaped_imp:
        error = {
            "line": _line_of(remaining_code, escaped_imp.start()),
            "code": "css_important_escaped",
            "message": "Escaped `!important` is not allowed.",
        }
        return "", (), (error,)
    warnings = ({"code": "css_important_removed", "count": count},) if count else ()
    return stripped, warnings, ()


def _css_error(errors: list[dict]) -> ResearchError:
    first = errors[0]
    return ResearchError(
        "THEME_CSS_INVALID",
        f"Custom CSS line {first['line']}: {first['message']}",
        exit_code=2,
        details={"errors": errors},
    )


# ---- what the server emits ---------------------------------------


def has_overrides(config: dict) -> bool:
    return config["preset"] != DEFAULT_PRESET or any(
        config["tokens"][mode] for mode in MODES
    )


def _block(selector: str, tokens: dict[str, str]) -> str:
    return f"{selector} {{\n{_declarations(tokens)}}}\n"


def render_theme_css(config: dict, settings: dict | None = None) -> str:
    """`theme.css`: the saved tokens (and non-default font sizes) in `user-tokens`.

    No tokens and default sizes mean no rules at all, so `cockpit` is byte-for-byte
    what `research.css` draws.
    """
    parts = []
    sizes = {
        key: f"{settings[key]}px"
        for key in ("ui_font_size", "prose_font_size")
        if settings and settings[key] != appearance.DEFAULTS[key]
    }
    if sizes:
        parts.append(
            _block(
                ":root", {key.replace("_", "-"): value for key, value in sizes.items()}
            )
        )
    tokens = config["tokens"]
    if tokens["light"]:
        parts.append(_block(':root:not([data-theme="dark"])', tokens["light"]))
    if tokens["dark"]:
        parts.append(_block(':root[data-theme="dark"]', tokens["dark"]))
        parts.append(
            "@media (prefers-color-scheme: dark) {\n"
            + _block(
                ':root[data-theme-mode="system"]:not([data-theme])', tokens["dark"]
            )
            + "}\n"
        )
    if not parts:
        return "/* expnote theme: no saved overrides (cockpit defaults). */\n"
    return "@layer user-tokens {\n" + "".join(parts) + "}\n"


def render_custom_css(config: dict, text: str) -> str:
    """`custom.css` as served: re-checked now, wrapped in layer `user-css`."""
    if not config["custom_css_enabled"] or not text.strip():
        return "/* expnote theme: custom CSS is off. */\n"
    try:
        clean, _ = check_css(text)
    except ResearchError as error:
        return f"/* expnote theme: custom.css was not served ({error.code}). */\n"
    return f"@layer user-css {{\n{clean}\n}}\n"


def fingerprint(config: dict, css: str, settings: dict | None = None) -> str:
    """A short stamp of everything that changes the served theme files."""
    payload = json.dumps(
        [
            config,
            css if config["custom_css_enabled"] else "",
            settings and [settings["ui_font_size"], settings["prose_font_size"]],
        ],
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def snapshot() -> dict:
    """What a page needs at request time (reads the config home fresh)."""
    layout = appearance.load_layout()
    config = load_config()
    css = load_custom_css()
    settings = layout["settings"]
    theme_css = render_theme_css(config, settings)
    return {
        "layout": layout,
        "config": config,
        "custom_css": css,
        "theme_css": theme_css,
        "has_tokens": theme_css.startswith("@layer"),
        "has_custom": config["custom_css_enabled"] and bool(css.strip()),
        "version": fingerprint(config, css, settings),
    }


def page_attributes(state: dict, *, safe: bool = False) -> dict[str, str]:
    """The `<html>` attributes that make the first paint right without script."""
    settings = state["layout"]["settings"]
    attrs = {
        "data-theme-mode": settings["theme"],
        "data-preset": DEFAULT_PRESET if safe else state["config"]["preset"],
        "data-density": settings["density"],
        "data-ui-font": settings["ui_font"],
        "data-code-font": settings["code_font"],
    }
    if settings["theme"] in MODES:
        attrs["data-theme"] = settings["theme"]
    return attrs


def head_links(state: dict, *, safe: bool = False) -> str:
    """The `<link>` tags for the saved theme files (none in safe mode)."""
    if safe:
        return ""
    version = state["version"]
    links = []
    if state["has_tokens"]:
        links.append(
            '<link id="expnoteTokensCss" rel="stylesheet" '
            f'href="/api/research/theme.css?v={version}">'
        )
    if state["has_custom"]:
        links.append(
            '<link id="expnoteCustomCss" rel="stylesheet" '
            f'href="/api/research/custom.css?v={version}">'
        )
    return "".join(links)


SAFE_BAR = (
    '<div class="theme-safe-bar" id="themeSafeBar" role="alert">'
    '<span data-i18n="common.theme.safeBar">Safe mode: the saved theme and custom '
    "CSS are switched off for this page.</span>"
    '<button class="btn small" id="themeSafeReset" type="button" '
    'data-i18n="common.theme.safeReset">Reset to cockpit</button>'
    '<a class="btn small" id="themeSafeLeave" href="?" '
    'data-i18n="common.theme.safeLeave">Leave safe mode</a></div>'
)


def apply_to_page(page: str, state: dict, *, safe: bool = False) -> str:
    """Inject attributes, stylesheet links and the safe-mode bar into the shell HTML."""
    attrs = "".join(f' {k}="{v}"' for k, v in page_attributes(state, safe=safe).items())
    page = re.sub(
        r"<html\b([^>]*)>", lambda m: f"<html{m.group(1)}{attrs}>", page, count=1
    )
    page = page.replace("<!--expnote-theme-links-->", head_links(state, safe=safe), 1)
    page = page.replace("<!--expnote-theme-guard-->", SAFE_BAR if safe else "", 1)
    return page


# ---- API payloads ------------------------------------------------


def schema_payload() -> dict:
    return {
        "groups": [
            {"id": group, "kind": kind, "tokens": list(names)}
            for group, kind, names in TOKEN_GROUPS
        ],
        "presets": [
            {
                "id": name,
                "label": PRESETS[name]["label"],
                "tokens": {mode: preset_tokens(name, mode) for mode in MODES},
            }
            for name in PRESETS
        ],
        "maxCssBytes": MAX_CSS_BYTES,
    }


def api_payload() -> dict:
    state = snapshot()
    return {
        "config": state["config"],
        "customCss": state["custom_css"],
        "schema": schema_payload(),
        "version": state["version"],
        "hasOverrides": has_overrides(state["config"]),
    }


def save_from_request(body: dict) -> tuple[dict, list[dict]]:
    """Apply a POST body (`preset`, `tokens`, `custom_css_enabled`, `custom_css`)."""
    if not isinstance(body, dict):
        raise _config_error("The request must be a JSON object.")
    current = load_config()
    merged = {
        **current,
        **{k: body[k] for k in ("preset", "tokens", "custom_css_enabled") if k in body},
    }
    css = body.get("custom_css")
    warnings: list[dict] = []
    if css is not None:
        _, warnings = check_css(css)
    elif merged.get("custom_css_enabled") and not load_custom_css().strip():
        merged["custom_css_enabled"] = False
    save_config(merged, css)
    return api_payload(), warnings


def export_bundle() -> dict:
    state = snapshot()
    config = state["config"]
    return {
        "kind": BUNDLE_KIND,
        "schema_version": SCHEMA_VERSION,
        "preset": config["preset"],
        "tokens": config["tokens"],
        "custom_css_enabled": config["custom_css_enabled"],
        "custom_css": state["custom_css"],
    }


def read_bundle(bundle: object) -> tuple[dict, str | None, list[dict]]:
    """Validate an exported theme bundle: `(config, custom_css, warnings)`."""
    if not isinstance(bundle, dict) or bundle.get("kind") not in (None, BUNDLE_KIND):
        raise _config_error("This is not an expnote theme file.")
    config = normalize_config(
        {k: v for k, v in bundle.items() if k not in ("kind", "custom_css")}
    )
    css = bundle.get("custom_css")
    warnings: list[dict] = []
    if css is not None:
        css, warnings = check_css(css)
    return config, css, warnings

"""One shell for `/` and `/research/`: bootstrap flags, workspace keys, page render.

The page is the same strict-CSP document either way; the server only injects what
differs per request: the write token, the theme attributes and links, and the
`expnote-bootstrap` capability flags (inert JSON in a `<meta>`, never a script).

Workspace keys let a link name a *registered* workspace without ever sending a path:
`current` is the workspace this server was started on, every other key is a short
stable hash of a registered workspace name that a research project links to. The
table is rebuilt per request (config is read at call time, never cached).
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from expnote import user_store
from expnote.research import themes
from expnote.research.agent_products import PRODUCTS
from expnote.research.errors import ResearchError
from expnote.research.registry import load_registry

CURRENT = "current"
TOKEN_PLACEHOLDER = '<meta name="expnote-token" content="">'
BOOTSTRAP_PLACEHOLDER = "<!--expnote-bootstrap-->"
ENTRY_ROOT = "root"
ENTRY_RESEARCH = "research"
LOGO_DIR = Path(__file__).resolve().parent / "static" / "avatars"


def bundled_logos() -> dict[str, str]:
    """`{product: file name}` of the logos shipped under `static/avatars/`."""
    return {
        p.stem: p.name
        for p in sorted(LOGO_DIR.glob("*"))
        if p.suffix in (".svg", ".png") and p.stem in PRODUCTS
    }


def workspace_key(name: str) -> str:
    """Stable short key for a registered workspace name (never a path)."""
    return "w" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:10]


@dataclass(frozen=True)
class LinkedWorkspace:
    key: str
    name: str


def linked_workspaces(current_name: str | None) -> list[LinkedWorkspace]:
    """Registered workspaces a research project links to, minus the current one.

    The list is the allowlist for `?ws=<key>`: a key outside it is never resolved.
    """
    from expnote.workspace import list_workspaces

    try:
        registered = {str(row["name"]) for row in list_workspaces()}
    except OSError:
        return []
    try:
        projects = load_registry().projects.values()
    except ResearchError:
        projects = []
    linked: list[str] = []
    for entry in projects:
        for name in entry.workspaces:
            if name in registered and name != current_name and name not in linked:
                linked.append(name)
    return [LinkedWorkspace(workspace_key(name), name) for name in sorted(linked)]


def resolve_key(key: str | None, current_name: str | None) -> str | None:
    """The registered workspace name behind `key`; None for `current` or unset.

    Raises KeyError when the key is not on the allowlist.
    """
    if not key or key == CURRENT:
        return None
    for item in linked_workspaces(current_name):
        if item.key == key:
            return item.name
    raise KeyError(key)


def bootstrap_payload(
    *,
    has_workspace: bool,
    has_research: bool,
    current_name: str | None,
    entry: str = ENTRY_ROOT,
) -> dict:
    """Capability flags the shell reads before it fetches anything else."""
    linked = linked_workspaces(current_name) if has_workspace else []
    workspaces = []
    if has_workspace:
        workspaces.append(
            {"key": CURRENT, "label": current_name or "expnote", "readonly": False}
        )
    workspaces += [
        {"key": item.key, "label": item.name, "readonly": True} for item in linked
    ]
    return {
        "hasWorkspace": has_workspace,
        "hasResearch": has_research,
        "entryContext": entry,
        "defaultWorkspace": CURRENT if has_workspace else None,
        "linkedWorkspaces": workspaces,
        # What the avatars need up front: names, shipped logos, user overrides.
        "agentProducts": PRODUCTS,
        "agentLogos": bundled_logos(),
        "avatars": user_store.list_avatars(),
    }


def _bootstrap_meta(payload: dict) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f'<meta name="expnote-bootstrap" content="{html.escape(text, quote=True)}">'


def render_shell(
    template: str,
    *,
    token: str,
    bootstrap: dict,
    safe_theme: bool = False,
) -> str:
    """The shell HTML for this request (theme, token and bootstrap injected)."""
    meta = f'<meta name="expnote-token" content="{html.escape(token, quote=True)}">'
    page = template.replace(TOKEN_PLACEHOLDER, meta, 1)
    page = page.replace(BOOTSTRAP_PLACEHOLDER, _bootstrap_meta(bootstrap), 1)
    return themes.apply_to_page(page, themes.snapshot(), safe=safe_theme)


def shell_template(static_dir: Path) -> str:
    return (static_dir / "research.html").read_text(encoding="utf-8")


_KEY_RE = re.compile(r"^(?:current|w[0-9a-f]{10})$")


def valid_key(key: str | None) -> bool:
    return key is None or bool(_KEY_RE.match(key))

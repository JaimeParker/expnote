"""Which agent PRODUCT wrote a message, and who a message mentions.

A product is the agent program (Claude Code, Codex, ...); the model is a
separate field (`author_model`). A slug is lowercase `[a-z0-9-]+`; any
well-formed one is accepted, the ones in `PRODUCTS` have a display name.

Rows written before schema v27 carry no product. `infer_product` guesses one
from the model name: it is a BEST GUESS (the same model runs in several
products), so an inferred value is always marked `productInferred`.
"""

from __future__ import annotations

import contextlib
import os
import re
from contextvars import ContextVar

from expnote.research.errors import ResearchError

PRODUCTS = {
    "claude-code": "Claude Code",
    "codex": "Codex",
    "gemini-cli": "Gemini CLI",
    "github-copilot": "GitHub Copilot",
    "pi": "pi",
    "cursor": "Cursor",
    "opencode": "OpenCode",
    "kiro": "Kiro",
    "antigravity": "Antigravity",
}

ENV = "EXPNOTE_AGENT_PRODUCT"
# Documented variables an agent sets in the shell commands it runs.
DETECT = (("CLAUDECODE", "claude-code"), ("GEMINI_CLI", "gemini-cli"))

SLUG_RE = re.compile(r"[a-z0-9-]+")
RESERVED = {"user", "web", "gui", "system", "agent"}

# A best guess for old rows: (pattern at the start of the model name, product).
INFERENCE = (
    (re.compile(r"claude"), "claude-code"),
    (re.compile(r"gemini"), "gemini-cli"),
    (re.compile(r"gpt|codex|o\d+($|-)"), "codex"),
    (re.compile(r"deepseek"), "pi"),
)

# `@slug`, not part of an email address, a path or a longer word.
MENTION_RE = re.compile(
    r"(?<![A-Za-z0-9_.@/\\-])@([A-Za-z0-9][A-Za-z0-9-]*)(?![A-Za-z0-9_@-])"
)
FENCE_RE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[`~]*[ \t]*$|\Z)")
SPAN_RE = re.compile(r"(?s)(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")

_ACTING: ContextVar[str | None] = ContextVar("expnote_agent_product", default=None)


def resolve(option=None, env=None):
    """The acting agent's product: `--product`, else $EXPNOTE_AGENT_PRODUCT,
    else what the environment shows (`DETECT`), else None."""
    env = os.environ if env is None else env
    raw, source = (option or "").strip(), "--product"
    if not raw:
        raw, source = (env.get(ENV) or "").strip(), ENV
    if raw:
        if not SLUG_RE.fullmatch(raw) or raw in RESERVED:
            raise ResearchError(
                "USAGE_BAD_VALUE",
                f"{source}={raw!r} is not an agent product",
                exit_code=2,
                remediation=f"use a lowercase slug such as {', '.join(PRODUCTS)}",
            )
        return raw
    for name, product in DETECT:
        if env.get(name) == "1":
            return product
    return None


@contextlib.contextmanager
def acting(product):
    """Stamp `product` on the agent rows written inside (CLI writes only: the
    web server never enters it)."""
    token = _ACTING.set(product)
    try:
        yield
    finally:
        _ACTING.reset(token)


def current():
    return _ACTING.get()


def infer_product(model=None, author_id=None):
    for value in (model, author_id):
        name = str(value or "").strip().lower().removeprefix("agent:")
        for pattern, product in INFERENCE:
            if pattern.match(name):
                return product
    return None


def product_of(row):
    """An agent row's product, stored or inferred; None for a user row."""
    if row.get("author_type") != "agent":
        return None
    return row.get("author_product") or infer_product(
        row.get("author_model"), row.get("author_id")
    )


def author_object(row):
    product = product_of(row)
    agent = row.get("author_type") == "agent"
    return {
        "type": row.get("author_type"),
        "id": row.get("author_id"),
        "product": product,
        "productName": PRODUCTS.get(product, product),
        "productInferred": bool(product and not row.get("author_product")),
        # "agent" is what an unnamed reply stored, not a model.
        "model": row.get("author_model")
        if agent and row.get("author_model") != "agent"
        else None,
    }


def with_author(row):
    """An annotation or reply row as it is shown: the row plus `author`."""
    return {**row, "author": author_object(row)}


def mentions(text, thread=()):
    """The products `text` mentions with `@slug` (any case): a known product,
    or one of `thread`. Code spans and fenced blocks do not mention."""
    plain = SPAN_RE.sub(" ", FENCE_RE.sub(" ", str(text or "")))
    named = {m.lower() for m in MENTION_RE.findall(plain)}
    return sorted(named & (PRODUCTS.keys() | set(thread)))


def awaits(product, agents):
    """Whether a thread awaiting `agents` is `product`'s to answer."""
    return product in agents or "*" in agents

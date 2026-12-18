"""Optional, pluggable semantic search over the derived search indexes.

Off unless `config_home()/semantic.toml` says `enabled = true` (or
`EXPNOTE_EMBEDDING_ENABLED=1`). Nothing is embedded, and no text leaves the
machine, before that opt-in. The vectors live in `semantic.sqlite`, beside
`xsearch.sqlite` under the data home: a rebuildable cache that is never part of
a backup and never touches the project state.

Embedders (zero new core dependencies):

- `openai_compat` (default), `openai`, `qwen`, `ollama`: an OpenAI-style
  `POST {base_url}/embeddings` over the standard library;
- `local`, `fastembed`, `sentence-transformers`: imported lazily, only when one
  of them is configured (`pip install 'expnote[semantic-local]'`).

Chunks come from the vault notes of the project snapshot and from the `xdocs`
rows of `xsearch.sqlite` (records, documents, annotations, runs, workspace
docs, benchmarks, collections, legacy decisions, todos). A build embeds only
the chunks whose text hash is new, reuses the rest and prunes what vanished;
a provider, model or dimension change rebuilds everything. A build is
all-or-nothing: the new file replaces the old one atomically.

At query time the vectors are ranked by cosine similarity (they are stored
L2-normalised as little-endian float32, so it is a dot product), each hit is
resolved against the live sources and the search filters, and the ranked list
joins the lexical legs of `xsearch.unified_search` by reciprocal rank fusion.
API keys are read from the environment and never stored, printed or put in an
error message.
"""

from __future__ import annotations

import array
import contextlib
import dataclasses
import hashlib
import importlib
import json
import math
import operator
import os
import re
import sqlite3
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from expnote.research import ref_text, xsearch
from expnote.research.errors import ResearchError
from expnote.research.refs import refuse_pending_recovery
from expnote.research.textkit import sha256_text
from expnote.workspace import config_home

SEMANTIC_SCHEMA = 1
CONFIG_NAME = "semantic.toml"
DB_NAME = "semantic.sqlite"
LOCK_NAME = "semantic.lock"
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
VAULT_NS = ("plan", "result", "evidence", "note")
INSTALL_HINT = "pip install 'expnote[semantic-local]'"

API_PROVIDERS = ("openai_compat", "qwen", "openai", "ollama")
LOCAL_PROVIDERS = ("local", "fastembed", "sentence-transformers")
PROVIDERS = (*API_PROVIDERS, *LOCAL_PROVIDERS)
LOCAL_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
_DEFAULTS = {
    "openai_compat": {"model": "", "base_url": "", "key_env": "", "batch": 25},
    "qwen": {
        "model": "text-embedding-v3",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "key_env": "DASHSCOPE_API_KEY",
        "batch": 10,
    },
    "openai": {
        "model": "text-embedding-3-small",
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
        "batch": 25,
    },
    "ollama": {
        "model": "nomic-embed-text",
        "base_url": "http://127.0.0.1:11434/v1",
        "key_env": "",
        "batch": 25,
    },
}
for _name in LOCAL_PROVIDERS:
    _DEFAULTS[_name] = {
        "model": LOCAL_MODEL, "base_url": "", "key_env": "", "batch": 32,
    }  # fmt: skip
_PROVIDER_ALIASES = {"sentence_transformers": "sentence-transformers"}
_FILE_KEYS = (
    "enabled", "provider", "model", "base_url", "api_key_env", "batch_size",
    "timeout_seconds", "max_chars", "dimensions",
)  # fmt: skip
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LOOPBACK = ("localhost", "127.0.0.1", "::1")

DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE embeddings(
  chunk_key TEXT PRIMARY KEY,
  ns TEXT NOT NULL,
  ref TEXT NOT NULL,
  path TEXT,
  section TEXT NOT NULL,
  title TEXT NOT NULL,
  text_sha256 TEXT NOT NULL,
  vector BLOB NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX embeddings_ns ON embeddings(ns);
"""


def unavailable(
    message: str, *, remediation: str | None = None, retryable: bool = False
) -> ResearchError:
    return ResearchError(
        "SEMANTIC_UNAVAILABLE",
        message,
        exit_code=6,
        remediation=remediation,
        retryable=retryable,
    )


def _invalid(message: str, remediation: str | None = None) -> ResearchError:
    return ResearchError(
        "CONFIG_INVALID", message, exit_code=6, remediation=remediation
    )


# ---- configuration ----------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class SemanticConfig:
    enabled: bool = False
    provider: str = "openai_compat"
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""
    batch_size: int = 25
    timeout_seconds: float = 30.0
    max_chars: int = 8000
    dimensions: int | None = None
    # The secret: never in repr, equality, `public()` or any message.
    api_key: str = dataclasses.field(default="", repr=False, compare=False)

    @property
    def is_local(self) -> bool:
        return self.provider in LOCAL_PROVIDERS

    def public(self) -> dict:
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "model": self.model or None,
            "baseUrl": self.base_url or None,
            "apiKeyEnv": self.api_key_env or None,
            "hasApiKey": bool(self.api_key),
            "batchSize": self.batch_size,
            "timeoutSeconds": self.timeout_seconds,
            "maxChars": self.max_chars,
            "dimensions": self.dimensions,
        }


def config_path() -> Path:
    return config_home() / CONFIG_NAME


def _read_file(path: Path) -> dict:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as error:
        raise _invalid(f"cannot read {path.name}: {type(error).__name__}") from None
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as error:
        raise _invalid(
            f"{path.name} is not valid TOML ({error}); it was left untouched",
            f"fix or remove {path}",
        ) from None
    unknown = sorted(set(data) - set(_FILE_KEYS))
    if unknown:
        hint = (
            " (keep keys out of the file: name an environment variable with "
            "`api_key_env`)"
            if any("key" in k and k != "api_key_env" for k in unknown)
            else ""
        )
        raise _invalid(
            f"{path.name} has unknown key(s) {unknown}; allowed: "
            f"{', '.join(_FILE_KEYS)}{hint}"
        )
    return data


def _env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value is not None and value.strip():
            return value.strip()
    return None


def _flag(value, where: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off", ""):
            return False
    raise _invalid(f"{where} must be a boolean")


def _text(value, where: str) -> str:
    if not isinstance(value, str):
        raise _invalid(f"{where} must be a string")
    return value.strip()


def _number(value, where: str, low: float, high: float, *, whole: bool) -> float:
    ok = isinstance(value, int | float) and not isinstance(value, bool)
    if ok and whole:
        ok = isinstance(value, int)
    if not ok or not low <= value <= high:
        kind = "an integer" if whole else "a number"
        raise _invalid(f"{where} must be {kind} from {low:g} to {high:g}")
    return value


def validate_base_url(url: str) -> str:
    """The normalised endpoint base: http(s) with a host, no credentials."""
    text = (url or "").strip()
    if not text or any(ord(c) < 33 or ord(c) == 127 for c in text):
        raise _invalid("base_url must be a non-empty URL without spaces")
    try:
        parts = urllib.parse.urlsplit(text)
        host = parts.hostname
        parts.port  # noqa: B018  (a bad port raises ValueError)
    except ValueError:
        raise _invalid("base_url is not a valid URL") from None
    if parts.scheme not in ("http", "https"):
        raise _invalid("base_url must use http:// or https://")
    if not host:
        raise _invalid("base_url needs a host")
    if parts.username is not None or parts.password is not None:
        raise _invalid("base_url must not contain credentials")
    if parts.query or parts.fragment:
        raise _invalid("base_url must not contain a query or fragment")
    return text.rstrip("/")


def resolve_config(*, provider: str | None = None, model: str | None = None):
    """The effective configuration: flags, then environment, then the file.

    Environment: `EXPNOTE_EMBEDDING_ENABLED`, `EXPNOTE_EMBEDDING_PROVIDER`
    (fallback `EMBEDDING_PROVIDER`), `..._MODEL`, `..._BASE_URL` and
    `..._API_KEY` (each with an `EMBEDDING_*` fallback). A corrupt file raises
    `CONFIG_INVALID`; nothing is ever written.
    """
    file = _read_file(config_path())
    enabled_raw = _env("EXPNOTE_EMBEDDING_ENABLED")
    enabled = (
        _flag(enabled_raw, "EXPNOTE_EMBEDDING_ENABLED")
        if enabled_raw is not None
        else _flag(file.get("enabled", False), "enabled")
    )
    chosen = (
        provider
        or _env("EXPNOTE_EMBEDDING_PROVIDER", "EMBEDDING_PROVIDER")
        or (_text(file["provider"], "provider") if "provider" in file else "")
        or "openai_compat"
    )
    chosen = _PROVIDER_ALIASES.get(chosen.lower(), chosen.lower())
    if chosen not in PROVIDERS:
        raise _invalid(f"provider must be one of {', '.join(PROVIDERS)}")
    default = _DEFAULTS[chosen]

    def pick(env_names: tuple[str, ...], key: str, fallback: str) -> str:
        return (
            _env(*env_names)
            or (_text(file[key], key) if key in file else "")
            or fallback
        )

    chosen_model = (
        model
        or pick(("EXPNOTE_EMBEDDING_MODEL", "EMBEDDING_MODEL"), "model", "")
        or default["model"]
    )
    base_url = (
        pick(("EXPNOTE_EMBEDDING_BASE_URL", "EMBEDDING_BASE_URL"), "base_url", "")
        or default["base_url"]
    )
    if base_url:
        base_url = validate_base_url(base_url)
    key_env = (
        _text(file["api_key_env"], "api_key_env") if "api_key_env" in file else ""
    ) or default["key_env"]
    if key_env and not _ENV_NAME.fullmatch(key_env):
        raise _invalid("api_key_env must be the NAME of an environment variable")
    api_key = _env("EXPNOTE_EMBEDDING_API_KEY", "EMBEDDING_API_KEY") or (
        (os.environ.get(key_env) or "").strip() if key_env else ""
    )
    if any(ord(c) < 32 or ord(c) == 127 for c in api_key):
        raise _invalid("the API key contains control characters")
    dimensions = file.get("dimensions")
    return SemanticConfig(
        enabled=enabled,
        provider=chosen,
        model=chosen_model,
        base_url=base_url,
        api_key_env=key_env,
        batch_size=int(
            _number(file.get("batch_size", default["batch"]), "batch_size", 1, 2048,
                    whole=True)
        ),
        timeout_seconds=float(
            _number(file.get("timeout_seconds", 30), "timeout_seconds", 1, 600,
                    whole=False)
        ),
        max_chars=int(
            _number(file.get("max_chars", 8000), "max_chars", 50, 100000, whole=True)
        ),
        dimensions=None
        if dimensions is None
        else int(_number(dimensions, "dimensions", 1, 65536, whole=True)),
        api_key=api_key,
    )  # fmt: skip


# ---- embedders --------------------------------------------------------------------


def _scrub(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the bearer key to another host: refuse them."""

    def redirect_request(self, *args, **kwargs):
        return None


class HttpEmbedder:
    """`POST {base_url}/embeddings`, OpenAI style, standard library only."""

    def __init__(self, cfg: SemanticConfig):
        if not cfg.base_url:
            raise _invalid(
                f"provider {cfg.provider} needs base_url "
                "(EXPNOTE_EMBEDDING_BASE_URL or semantic.toml)"
            )
        if not cfg.model:
            raise _invalid(
                f"provider {cfg.provider} needs model "
                "(EXPNOTE_EMBEDDING_MODEL or semantic.toml)"
            )
        parts = urllib.parse.urlsplit(cfg.base_url)
        if cfg.api_key and parts.scheme == "http" and parts.hostname not in _LOOPBACK:
            raise _invalid(
                "refusing to send the API key over plain http to a non-local host"
            )
        self.cfg = cfg
        self.url = f"{cfg.base_url.rstrip('/')}/embeddings"

    def embed(self, texts: list[str]) -> list[list[float]]:
        cfg = self.cfg
        payload: dict = {
            "model": cfg.model, "input": texts, "encoding_format": "float",
        }  # fmt: skip
        if cfg.dimensions:
            payload["dimensions"] = cfg.dimensions
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "expnote-semantic",
        }
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        request = urllib.request.Request(  # noqa: S310  (scheme validated)
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            with opener.open(request, timeout=cfg.timeout_seconds) as response:
                length = response.headers.get("Content-Length")
                if length and length.isdigit() and int(length) > MAX_RESPONSE_BYTES:
                    raise unavailable("the embedding response is too large")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except ResearchError:
            raise
        except urllib.error.HTTPError as error:
            error.close()
            hint = (
                f"check the API key ({cfg.api_key_env or 'EXPNOTE_EMBEDDING_API_KEY'})"
                if error.code in (401, 403)
                else None
            )
            raise unavailable(
                f"the embedding endpoint answered HTTP {error.code}",
                remediation=hint,
                retryable=error.code >= 500 or error.code == 429,
            ) from None
        except TimeoutError:
            raise unavailable(
                "the embedding endpoint did not answer within "
                f"{cfg.timeout_seconds:g}s",
                retryable=True,
            ) from None
        except (urllib.error.URLError, OSError, ValueError) as error:
            reason = getattr(error, "reason", error)
            raise unavailable(
                _scrub(
                    f"the embedding endpoint is unreachable ({type(reason).__name__})",
                    cfg.api_key,
                ),
                retryable=True,
            ) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise unavailable("the embedding response is too large")
        return self._parse(raw, len(texts))

    @staticmethod
    def _parse(raw: bytes, expected: int) -> list[list[float]]:
        try:
            body = json.loads(raw.decode("utf-8"))
            items = body["data"]
            if not isinstance(items, list) or not all(
                isinstance(i, dict) and isinstance(i.get("embedding"), list)
                for i in items
            ):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise unavailable(
                "the embedding endpoint did not return OpenAI-style JSON"
            ) from None
        if len(items) != expected:
            raise unavailable(
                f"the embedding endpoint returned {len(items)} vectors for "
                f"{expected} inputs"
            )
        indexes = [i.get("index") for i in items]
        if all(isinstance(n, int) for n in indexes) and sorted(indexes) == list(
            range(expected)
        ):
            items = sorted(items, key=lambda i: i["index"])
        return [i["embedding"] for i in items]


class LocalEmbedder:
    """fastembed, else sentence-transformers; imported only when this is built."""

    def __init__(self, cfg: SemanticConfig):
        self.cfg = cfg
        self._encode = self._load()

    def _load(self):
        cfg = self.cfg
        order = (
            ["sentence_transformers"]
            if cfg.provider == "sentence-transformers"
            else ["fastembed"]
            if cfg.provider == "fastembed"
            else ["fastembed", "sentence_transformers"]
        )
        for name in order:
            try:
                module = importlib.import_module(name)
            except ImportError:
                continue
            try:
                if name == "fastembed":
                    model = module.TextEmbedding(model_name=cfg.model)
                    return lambda texts: list(model.embed(texts))
                model = module.SentenceTransformer(cfg.model)
                return lambda texts: model.encode(texts, normalize_embeddings=True)
            except Exception as error:  # noqa: BLE001  (model download, ...)
                raise unavailable(
                    f"the local embedding model {cfg.model!r} could not be "
                    f"loaded ({type(error).__name__})"
                ) from None
        raise unavailable(
            f"provider {cfg.provider} needs a local embedding package, which is "
            "not installed",
            remediation=INSTALL_HINT,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return [[float(x) for x in vec] for vec in self._encode(texts)]
        except Exception as error:  # noqa: BLE001
            raise unavailable(
                f"the local embedder failed ({type(error).__name__})"
            ) from None


def make_embedder(cfg: SemanticConfig):
    return LocalEmbedder(cfg) if cfg.is_local else HttpEmbedder(cfg)


def _pack(vector) -> bytes:
    data = array.array("f", vector)
    if sys.byteorder == "big":
        data.byteswap()
    return data.tobytes()


def _unpack(blob: bytes) -> array.array:
    data = array.array("f")
    data.frombytes(blob)
    if sys.byteorder == "big":
        data.byteswap()
    return data


def embed_texts(
    embedder, cfg: SemanticConfig, texts: list[str], dims: int | None = None
) -> list[bytes]:
    """L2-normalised little-endian float32 vectors, one per text, in order."""
    out: list[bytes] = []
    want = dims or cfg.dimensions
    for start in range(0, len(texts), cfg.batch_size):
        batch = texts[start : start + cfg.batch_size]
        raw = embedder.embed(batch)
        if len(raw) != len(batch):
            raise unavailable(
                f"the embedder returned {len(raw)} vectors for {len(batch)} inputs"
            )
        for vector in raw:
            if not isinstance(vector, list | tuple) or not vector:
                raise unavailable("the embedder returned an empty vector")
            if not all(
                isinstance(x, int | float)
                and not isinstance(x, bool)
                and math.isfinite(x)
                for x in vector
            ):
                raise unavailable("the embedder returned a non-numeric vector")
            if want is None:
                want = len(vector)
            if len(vector) != want:
                raise unavailable(
                    f"the embedder returned {len(vector)} dimensions, expected {want}"
                )
            norm = math.sqrt(math.fsum(x * x for x in vector))
            if norm == 0 or not math.isfinite(norm):
                raise unavailable("the embedder returned a zero vector")
            out.append(_pack([x / norm for x in vector]))
    return out


# ---- the cache file ---------------------------------------------------------------


def semantic_path(project_id: str) -> Path:
    return xsearch.xsearch_dir(project_id) / DB_NAME


def _remove(path: Path) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(str(path) + suffix)


@dataclasses.dataclass
class IndexInfo:
    path: Path
    meta: dict
    chunks: int
    by_ns: dict[str, int]

    @property
    def dims(self) -> int:
        return int(self.meta.get("dimensions") or 0)


def read_index(project_id: str) -> IndexInfo | None:
    """The built file when it is a readable semantic index of this project."""
    path = semantic_path(project_id)
    if not path.is_file():
        return None
    try:
        conn = xsearch.open_reader(path)
    except sqlite3.Error:
        return None
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
        by_ns = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT ns, COUNT(*) FROM embeddings GROUP BY ns ORDER BY ns"
            )
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if (
        meta.get("semantic_schema") != str(SEMANTIC_SCHEMA)
        or meta.get("project_id") != project_id
    ):
        return None
    return IndexInfo(path, meta, sum(by_ns.values()), by_ns)


def compatible(info: IndexInfo, cfg: SemanticConfig) -> bool:
    """The vectors were made by the configured provider and model."""
    return (
        info.meta.get("provider") == cfg.provider
        and info.meta.get("model") == cfg.model
        and (cfg.dimensions is None or info.dims == cfg.dimensions)
    )


# ---- the corpus -------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Chunk:
    key: str
    ns: str
    ref: str
    path: str | None
    section: str
    title: str
    text: str
    sha: str


def chunk_key(ns: str, ref: str, path: str | None, section: str) -> str:
    raw = json.dumps([ns, ref, path or "", section], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _embed_text(title: str, body: str, cfg: SemanticConfig) -> str:
    return f"{title}\n\n{body}".strip()[: cfg.max_chars]


@dataclasses.dataclass
class VaultNote:
    note: object
    rel: str
    ns: str
    ref: str
    raw_type: str | None
    kind: str | None
    status: str | None
    entity_id: str | None
    plan_id: str | None

    @property
    def offset(self) -> int:
        """Lines of frontmatter before the body."""
        note = self.note
        return note.text[: len(note.text) - len(note.body)].count("\n")


def vault_notes(view) -> list[VaultNote]:
    """The notes the project view shows (split layout: stored state applied)."""
    indexed = {
        r["rel"]: r
        for r in view.conn.execute(
            "SELECT f.rel, n.entity_id, n.plan_id FROM notes n "
            "JOIN files f ON f.id = n.file_id WHERE f.is_conflict = 0"
        )
    }
    out: list[VaultNote] = []
    for note in view.snapshot.notes:
        raw_type = note.type
        if note.is_carried or (
            view.snapshot.separated_decisions
            and (raw_type or "") == "engineering-decision-log"
        ):
            continue  # carried documents are `doc` rows of xsearch
        rel = view.vault_rel(note)
        row = indexed.get(rel)
        raw_eid = note.get("id") or note.get("plan_id") or note.get("decision_id")
        entity_id = (
            row["entity_id"]
            if row is not None
            else (raw_eid if isinstance(raw_eid, str) else None)
        )
        raw_plan = note.get("plan")
        plan_id = (
            row["plan_id"]
            if row is not None
            else (raw_plan if isinstance(raw_plan, str) else None)
        )
        status = note.get("status")
        ns, ref = xsearch._vault_key(
            {"path": rel, "type": raw_type, "entityId": entity_id, "stem": note.stem},
            view,
        )
        if ns not in VAULT_NS:
            continue
        out.append(
            VaultNote(
                note, rel, ns, ref, raw_type,
                view.profile.legacy_type_map.get(raw_type or "", raw_type),
                status if isinstance(status, str) else None, entity_id, plan_id,
            )
        )  # fmt: skip
    return out


def collect_chunks(view, xpath: Path | None, cfg: SemanticConfig) -> list[Chunk]:
    """Every embeddable chunk, in a stable order (first one of a key wins)."""
    chunks: dict[str, Chunk] = {}

    def add(ns, ref, path, section, title, body):
        if not body.strip():
            return
        key = chunk_key(ns, ref, path, section)
        if key not in chunks:
            text = _embed_text(title, body, cfg)
            chunks[key] = Chunk(
                key, ns, ref, path, section, title, text, sha256_text(text)
            )

    for entry in vault_notes(view):
        for part in ref_text.chunks(entry.note.body):
            add(
                entry.ns, entry.ref, entry.rel, part["section"], entry.note.stem,
                part["text"],
            )  # fmt: skip
    if xpath is not None:
        conn = xsearch.open_reader(xpath)
        try:
            for row in conn.execute(
                "SELECT ns, ref, section, title, source, body FROM xdocs "
                "ORDER BY ns, ref, section, id"
            ):
                add(
                    row["ns"], row["ref"], row["source"], row["section"],
                    row["title"], row["body"],
                )  # fmt: skip
        finally:
            conn.close()
    return list(chunks.values())


def corpus_stamp(chunks: list[Chunk]) -> str:
    digest = hashlib.sha256()
    for chunk in sorted(chunks, key=lambda c: c.key):
        digest.update(f"{chunk.key}:{chunk.sha}\n".encode())
    return digest.hexdigest()


# ---- build ------------------------------------------------------------------------


def check_provider(provider: str | None) -> None:
    if provider is not None and (
        _PROVIDER_ALIASES.get(provider.lower(), provider.lower()) not in PROVIDERS
    ):
        raise ResearchError(
            "USAGE_BAD_OPTION",
            f"--provider is one of {', '.join(PROVIDERS)}",
            exit_code=2,
        )


def _old_hashes(path: Path) -> dict[str, str]:
    try:
        conn = xsearch.open_reader(path)
    except sqlite3.Error:
        return {}
    try:
        return dict(conn.execute("SELECT chunk_key, text_sha256 FROM embeddings"))
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def build_semantic(
    view,
    cfg: SemanticConfig,
    *,
    force: bool = False,
    dry_run: bool = False,
    embedder=None,
) -> tuple[dict, list[dict]]:
    """Bring `semantic.sqlite` up to date; `(data, warnings)`.

    A dry run reads the sources and the old file only: no request, no write.
    """
    pid = view.project_id
    refuse_pending_recovery(pid)
    if not cfg.enabled and not dry_run:
        raise unavailable(
            "semantic search is disabled; building would send note text to the "
            "configured provider",
            remediation="set `enabled = true` in semantic.toml "
            "(or EXPNOTE_EMBEDDING_ENABLED=1) to opt in",
        )
    state = xsearch.ensure_xsearch(view)
    path = semantic_path(pid)
    with contextlib.ExitStack() as stack:
        if not dry_run:
            stack.enter_context(xsearch._lock(xsearch.xsearch_dir(pid), LOCK_NAME))
        chunks = collect_chunks(view, state.path, cfg)
        info = read_index(pid)
        old = _old_hashes(path) if info is not None else {}
        rebuild = None
        if force:
            rebuild = "forced"
        elif info is not None and not compatible(info, cfg):
            rebuild = "provider, model or dimensions changed"
        reusable = {} if rebuild else old
        wanted = {c.key for c in chunks}
        embed_chunks = [c for c in chunks if reusable.get(c.key) != c.sha]
        reused = len(chunks) - len(embed_chunks)
        pruned = len(set(old) - wanted)
        data = {
            "provider": cfg.provider,
            "model": cfg.model or None,
            "total": len(chunks),
            "reused": reused,
            "rebuild": rebuild,
        }
        if dry_run:
            data |= {
                "dryRun": True,
                "enabled": cfg.enabled,
                "toEmbed": len(embed_chunks),
                "toPrune": pruned,
                "estimatedChars": sum(len(c.text) for c in embed_chunks),
            }
            return data, state.warnings
        dims = (info.dims if info is not None and not rebuild else 0) or None
        vectors = (
            embed_texts(
                embedder or make_embedder(cfg),
                cfg,
                [c.text for c in embed_chunks],
                dims,
            )
            if embed_chunks
            else []
        )
        if vectors:
            dims = len(vectors[0]) // 4
        data |= {
            "built": True, "dimensions": dims or 0, "embedded": len(embed_chunks),
            "pruned": pruned, "path": str(path),
        }  # fmt: skip
        if embed_chunks or pruned or rebuild or info is None:
            _write(path, pid, cfg, chunks, embed_chunks, vectors, dims or 0, info,
                   bool(rebuild))  # fmt: skip
    return data, state.warnings


def _write(
    path: Path, pid: str, cfg: SemanticConfig, chunks: list[Chunk],
    embedded: list[Chunk], vectors: list[bytes], dims: int, info: IndexInfo | None,
    rebuild: bool,
) -> None:  # fmt: skip
    """A new file beside the old one, moved into place atomically."""
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    fresh = {c.key: v for c, v in zip(embedded, vectors, strict=True)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".building")
    _remove(tmp)
    conn = sqlite3.connect(tmp)
    try:
        conn.executescript(DDL)
        old_rows: dict[str, tuple] = {}
        if info is not None and not rebuild:
            reader = xsearch.open_reader(path)
            try:
                old_rows = {
                    r[0]: (r[1], r[2])
                    for r in reader.execute(
                        "SELECT chunk_key, vector, updated_at FROM embeddings"
                    )
                }
            finally:
                reader.close()
        rows = []
        for chunk in chunks:
            if chunk.key in fresh:
                vector, stamp = fresh[chunk.key], now
            else:
                vector, stamp = old_rows[chunk.key]
            rows.append(
                (chunk.key, chunk.ns, chunk.ref, chunk.path, chunk.section,
                 chunk.title, chunk.sha, vector, stamp)
            )  # fmt: skip
        conn.executemany("INSERT INTO embeddings VALUES(?,?,?,?,?,?,?,?,?)", rows)
        meta = {
            "semantic_schema": str(SEMANTIC_SCHEMA),
            "project_id": pid,
            "provider": cfg.provider,
            "model": cfg.model,
            "dimensions": str(dims),
            "built_at": now,
            "source_stamp": corpus_stamp(chunks),
        }
        conn.executemany("INSERT INTO meta VALUES(?,?)", meta.items())
        conn.commit()
    except BaseException:
        conn.close()
        _remove(tmp)
        raise
    conn.close()
    for suffix in ("-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(str(path) + suffix)
    os.replace(tmp, path)


def clear_semantic(project_id: str) -> dict:
    path = semantic_path(project_id)
    existed = path.is_file()
    with xsearch._lock(xsearch.xsearch_dir(project_id), LOCK_NAME):
        _remove(path)
        _remove(path.with_name(path.name + ".building"))
    return {"cleared": existed, "path": str(path)}


def semantic_stats(view, cfg: SemanticConfig) -> dict:
    pid = view.project_id
    info = read_index(pid)
    data = {**cfg.public(), "path": str(semantic_path(pid)), "built": info is not None}
    if info is None:
        return data | {
            "chunks": 0, "byNamespace": {}, "builtAt": None, "compatible": None,
            "stale": None, "sizeBytes": 0,
        }  # fmt: skip
    state = xsearch.ensure_xsearch(view)
    stale = None
    if state.path is not None:
        stale = corpus_stamp(collect_chunks(view, state.path, cfg)) != info.meta.get(
            "source_stamp"
        )
    return data | {
        "chunks": info.chunks,
        "byNamespace": info.by_ns,
        "dimensions": info.dims,
        "builtAt": info.meta.get("built_at"),
        "builtWith": {
            "provider": info.meta.get("provider"), "model": info.meta.get("model"),
        },
        "compatible": compatible(info, cfg),
        "stale": stale,
        "sizeBytes": info.path.stat().st_size,
    }  # fmt: skip


# ---- query ------------------------------------------------------------------------


def _numpy():
    try:
        import numpy
    except ImportError:
        return None
    return numpy


def _sumprod(a, b) -> float:
    fast = getattr(math, "sumprod", None)
    return fast(a, b) if fast else sum(map(operator.mul, a, b))


def score_blobs(query: bytes, blobs: list[bytes], dims: int) -> list[float]:
    """Cosine similarities (the vectors are unit length): one dot product each."""
    np = _numpy()
    if np is not None and blobs:
        matrix = np.frombuffer(b"".join(blobs), dtype="<f4").reshape(len(blobs), dims)
        return (matrix @ np.frombuffer(query, dtype="<f4")).tolist()
    q = _unpack(query)
    return [_sumprod(q, _unpack(blob)) for blob in blobs]


@dataclasses.dataclass
class Prepared:
    cfg: SemanticConfig
    info: IndexInfo


def prepare(project_id: str, mode: str) -> Prepared | None:
    """Config and index of a semantic query, or None when `auto` finds none.

    `hybrid` and `semantic` raise `SEMANTIC_UNAVAILABLE` instead; a corrupt
    config file raises `CONFIG_INVALID` whatever the mode.
    """
    cfg = resolve_config()
    quiet = mode == "auto"
    if not cfg.enabled:
        if quiet:
            return None
        raise unavailable(
            "semantic search is disabled",
            remediation="set `enabled = true` in semantic.toml "
            "(or EXPNOTE_EMBEDDING_ENABLED=1), then `expnote index semantic build`",
        )
    info = read_index(project_id)
    if info is None:
        if quiet:
            return None
        raise unavailable(
            "no semantic index is built for this project",
            remediation="expnote index semantic build",
        )
    if not compatible(info, cfg):
        if quiet:
            return None
        raise unavailable(
            "the semantic index was built with "
            f"{info.meta.get('provider')}/{info.meta.get('model')}, not the "
            f"configured {cfg.provider}/{cfg.model}",
            remediation="expnote index semantic build",
        )
    return Prepared(cfg, info)


def _wanted_links(view, filters) -> set[str] | None:
    link = filters.backlinks_of or filters.linked_to
    return xsearch._link_target_folds(view, link) if link else None


def _vault_passes(view, entry: VaultNote, filters, wanted_links, accept) -> bool:
    if filters.note_type and filters.note_type not in (entry.raw_type, entry.kind):
        return False
    if filters.plan and filters.plan not in (entry.plan_id, entry.entity_id):
        return False
    if filters.status and entry.status != filters.status:
        return False
    if wanted_links is not None:
        from expnote.research.extract import extract_links
        from expnote.research.textkit import fold, link_stem

        note = entry.note
        fm_len = len(note.text) - len(note.body)
        if not any(
            fold(link_stem(r.target)) in wanted_links
            for r in extract_links(note.text, fm_len)
        ):
            return False
    return accept({"ns": entry.ns, "type": entry.raw_type})


def semantic_leg(
    prepared: Prepared,
    view,
    query: str,
    filters,
    options,
    *,
    decision_scope: str,
    use_vault: bool,
    spaces: list[str] | None,
    xpath: Path | None,
    terms: list[str],
    embedder=None,
) -> list[dict]:
    """Ranked hits (best first) shaped like the entries of `unified_search`.

    Every hit is resolved against the live sources and passes the same
    namespace, kind, status, workspace and vault filters as a lexical hit; a
    chunk whose source is gone or changed shape is dropped.
    """
    cfg, info = prepared.cfg, prepared.info
    [vector] = embed_texts(
        embedder or make_embedder(cfg), cfg, [query[: cfg.max_chars]], info.dims
    )
    allowed = set()
    if use_vault:
        allowed |= {n for n in VAULT_NS if not options.ns or n in options.ns}
    if spaces != []:
        allowed |= {
            n
            for n in (xsearch.ALL_NS if spaces is None else spaces)
            if n not in VAULT_NS
        }
    if not allowed:
        return []
    marks = ",".join("?" * len(allowed))
    reader = xsearch.open_reader(info.path)
    try:
        rows = [
            r
            for r in reader.execute(
                "SELECT chunk_key, ns, ref, path, section, vector FROM embeddings "
                f"WHERE ns IN ({marks})",
                sorted(allowed),
            )
            if len(r["vector"]) == info.dims * 4
        ]
    finally:
        reader.close()
    scores = score_blobs(vector, [r["vector"] for r in rows], info.dims)
    ranked = sorted(
        zip(scores, rows, strict=True),
        key=lambda sr: (-round(sr[0], 6), sr[1]["ns"], sr[1]["ref"],
                        sr[1]["path"] or "", sr[1]["section"]),
    )  # fmt: skip
    vault = (
        {e.rel: e for e in vault_notes(view)}
        if any(r["ns"] in VAULT_NS for _, r in ranked)
        else {}
    )
    wanted_links = _wanted_links(view, filters) if vault else None

    def accept(h: dict) -> bool:
        return (not options.ns or h["ns"] in options.ns) and (
            not options.kind or h["type"] == options.kind
        )

    xconn = xsearch.open_reader(xpath) if xpath is not None else None
    chunk_cache: dict[str, dict[str, dict]] = {}
    where, params = xsearch._scope_filter(
        None, options.kind, options.status, options.workspace, decision_scope
    )
    sql = (
        "SELECT d.* FROM xdocs d WHERE d.ns = ? AND d.ref = ? AND d.section = ?"
        + "".join(f" AND {w}" for w in where)
    )
    found: dict[tuple, dict] = {}
    try:
        for _, row in ranked:
            if len(found) >= xsearch.LEG_DEPTH:
                break
            if row["ns"] in VAULT_NS:
                entry = vault.get(row["path"])
                if (
                    entry is None
                    or (entry.ns, entry.ref) != (row["ns"], row["ref"])
                    or not _vault_passes(view, entry, filters, wanted_links, accept)
                ):
                    continue
                parts = chunk_cache.get(entry.rel)
                if parts is None:
                    parts = chunk_cache[entry.rel] = {
                        p["section"]: p for p in ref_text.chunks(entry.note.body)
                    }
                part = parts.get(row["section"])
                if part is None:
                    continue
                line, text = xsearch.first_match(
                    part["text"], part["start"] + entry.offset, terms
                )
                snippet = ref_text.one_line(text, xsearch.SNIPPET_LIMIT)
                hit = {
                    "ns": entry.ns, "ref": entry.ref, "kind": entry.raw_type,
                    "status": entry.status, "title": entry.note.stem,
                    "section": row["section"],
                    "lineStart": part["start"] + entry.offset,
                    "lineEnd": part["end"] + entry.offset, "path": entry.rel,
                    "line": line, "moreSections": 0,
                    "snippet": f"{entry.rel}:{line}: {snippet}",
                    "stem": entry.note.stem, "type": entry.raw_type,
                    "entityId": entry.entity_id,
                }  # fmt: skip
                key = xsearch._hit_key(entry.ns, entry.ref, entry.rel)
            else:
                if xconn is None:
                    continue
                found_row = xconn.execute(
                    sql, [row["ns"], row["ref"], row["section"], *params]
                ).fetchone()
                if found_row is None:
                    continue
                hit = xsearch._xhit({**dict(found_row), "moreSections": 0}, terms)
                hit |= {"stem": hit["ref"], "type": hit["kind"], "entityId": hit["ref"]}
                key = xsearch._hit_key(hit["ns"], hit["ref"], found_row["source"])
            if key in found:
                found[key]["moreSections"] += 1
                continue
            found[key] = hit
    finally:
        if xconn is not None:
            xconn.close()
    return [{**hit, "_key": key} for key, hit in found.items()]


def semantic_meta(prepared: Prepared) -> dict:
    return {
        "used": True,
        "provider": prepared.cfg.provider,
        "model": prepared.cfg.model,
        "chunks": prepared.info.chunks,
    }

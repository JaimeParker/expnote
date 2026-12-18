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
all-or-nothing: the new file replaces the old one atomically. Unless
`chunk_filter = false`, chunk text first goes through `semantic_filter`: numeric
table rows and dumps are cut and each run becomes one compact chunk, so the
(paid) request holds prose meaning only (lexical search covers the rest).

At query time the vectors are ranked by cosine similarity (they are stored
L2-normalised as little-endian float32, so it is a dot product) by
`vecindex`: exact over a matrix read once per index file, or an optional ANN
file above `ann_min_chunks`. Each hit is resolved against the live sources and
the search filters, and the ranked list joins the lexical legs of
`xsearch.unified_search` by reciprocal rank fusion. A query is embedded with the
model's query instruction (`Instruct: <task>\nQuery: <q>`, none on documents)
and its vector is cached by hash. Long sections are cut into overlapping
windows that keep the note title. API keys come from the environment, else
from a key file that nobody but the owner may read; they are never stored,
printed or put in an error message.
"""

from __future__ import annotations

import array
import contextlib
import dataclasses
import hashlib
import importlib
import itertools
import json
import math
import os
import re
import sqlite3
import stat
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

from expnote.research import ref_text, semantic_filter, vecindex, xsearch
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

API_PROVIDERS = ("openai_compat", "qwen", "openai", "siliconflow", "ollama")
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
    # https://docs.siliconflow.cn: `POST /v1/embeddings`, at most 32 inputs per
    # request, `dimensions` for the Qwen3 family (Matryoshka, native 4096).
    "siliconflow": {
        "model": "Qwen/Qwen3-Embedding-8B",
        "base_url": "https://api.siliconflow.cn/v1",
        "key_env": "SILICONFLOW_API_KEY",
        "batch": 16,
        "timeout": 60,
        "max_chars": 4000,
        "chunk_chars": 1200,
        "chunk_overlap": 150,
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
    "enabled", "provider", "model", "base_url", "api_key_env", "api_key_file",
    "batch_size", "timeout_seconds", "max_chars", "dimensions", "query_instruction",
    "chunk_chars", "chunk_overlap", "ann", "ann_min_chunks", "chunk_filter",
    "min_chunk_chars",
)  # fmt: skip
KEY_FILE_NAME = "semantic.key"
DEFAULT_TASK = (
    "Given a search query over research notes, experiment records and "
    "documents, retrieve the passages that are relevant to the query"
)
_INSTRUCTED_MODEL = re.compile(r"qwen3.*embedding", re.IGNORECASE)
ANN_MODES = ("auto", "off")
RATE_LIMIT_RETRIES = 4
RETRY_MAX_WAIT = 60
QUERY_CACHE_MAX = 500
QUERY_CACHE_NAME = "semantic-queries.sqlite"
_sleep = time.sleep
_QUERY_MEM: dict[str, bytes] = {}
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
    chunk_chars: int = 2000
    chunk_overlap: int = 200
    query_task: str | None = None
    ann: str = "auto"
    ann_min_chunks: int = vecindex.ANN_MIN_CHUNKS
    chunk_filter: bool = True
    min_chunk_chars: int = semantic_filter.DEFAULT_MIN_CHARS
    api_key_file: str = ""
    api_key_source: str | None = None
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
            "apiKeySource": self.api_key_source,
            "apiKeyFile": self.api_key_file or None,
            "batchSize": self.batch_size,
            "timeoutSeconds": self.timeout_seconds,
            "maxChars": self.max_chars,
            "dimensions": self.dimensions,
            "chunkChars": self.chunk_chars,
            "chunkOverlap": self.chunk_overlap,
            "queryInstruction": self.query_task,
            "ann": self.ann,
            "annMinChunks": self.ann_min_chunks,
            "chunkFilter": self.chunk_filter,
            "minChunkChars": self.min_chunk_chars,
        }


def config_path() -> Path:
    return config_home() / CONFIG_NAME


_TASK_OVERRIDE: tuple[str | None] | None = None


@contextlib.contextmanager
def query_task_override(task: str | None):
    """Use `task` as the query instruction (None: none) inside the block."""
    global _TASK_OVERRIDE
    _TASK_OVERRIDE = (task,)
    try:
        yield
    finally:
        _TASK_OVERRIDE = None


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
            " (keep keys out of this file: name an environment variable with "
            "`api_key_env`, or put the key alone in the file `api_key_file` names)"
            if any("key" in k for k in unknown)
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


def _read_key_file(path: Path, *, explicit: bool) -> str:
    """The key of a one-line file only its owner can read (never echoed)."""
    try:
        info = path.stat()
    except FileNotFoundError:
        if explicit:
            raise _invalid(f"api_key_file {path} does not exist") from None
        return ""
    except OSError as error:
        raise _invalid(
            f"cannot read api_key_file {path}: {type(error).__name__}"
        ) from None
    if not stat.S_ISREG(info.st_mode):
        raise _invalid(f"api_key_file {path} is not a regular file")
    if os.name == "posix" and info.st_mode & 0o077:
        raise _invalid(
            f"api_key_file {path} is readable by group or others "
            f"(mode {info.st_mode & 0o777:03o})",
            f"chmod 600 {path}",
        )
    try:
        key = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as error:
        raise _invalid(
            f"cannot read api_key_file {path}: {type(error).__name__}"
        ) from None
    if not key or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in key):
        raise _invalid(
            f"api_key_file {path} must hold the key only: one line, no spaces",
            "write just the key into the file (no `KEY=` prefix, no quotes)",
        )
    return key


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
    (fallback `EMBEDDING_PROVIDER`), `..._MODEL`, `..._BASE_URL`, `..._API_KEY`
    and `..._API_KEY_FILE` (each with an `EMBEDDING_*` fallback, except the
    file). The key: the environment, else the key file (`api_key_file`, default
    `semantic.key` in the config home; owner-only). A corrupt file raises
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
    key_source = "env" if api_key else None
    file_raw = _env("EXPNOTE_EMBEDDING_API_KEY_FILE") or (
        _text(file["api_key_file"], "api_key_file") if "api_key_file" in file else ""
    )
    key_path = (
        Path(file_raw).expanduser() if file_raw else config_home() / KEY_FILE_NAME
    )
    if not key_path.is_absolute():
        key_path = config_home() / key_path
    if not api_key and (file_raw or chosen not in (*LOCAL_PROVIDERS, "ollama")):
        api_key = _read_key_file(key_path, explicit=bool(file_raw))
        key_source = "file" if api_key else None
    dimensions = file.get("dimensions")
    chunk_chars = int(
        _number(file.get("chunk_chars", default.get("chunk_chars", 2000)),
                "chunk_chars", 200, 100000, whole=True)
    )  # fmt: skip
    chunk_overlap = int(
        _number(file.get("chunk_overlap", default.get("chunk_overlap", 200)),
                "chunk_overlap", 0, 50000, whole=True)
    )  # fmt: skip
    if chunk_overlap * 2 > chunk_chars:
        raise _invalid("chunk_overlap must be at most half of chunk_chars")
    ann = _text(file.get("ann", "auto"), "ann").lower()
    if ann not in ANN_MODES:
        raise _invalid(f"ann must be one of {', '.join(ANN_MODES)}")
    if "query_instruction" in file:
        task = _text(file["query_instruction"], "query_instruction") or None
    else:
        task = DEFAULT_TASK if _INSTRUCTED_MODEL.search(chosen_model) else None
    cfg = SemanticConfig(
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
            _number(file.get("timeout_seconds", default.get("timeout", 30)),
                    "timeout_seconds", 1, 600, whole=False)
        ),
        max_chars=int(
            _number(file.get("max_chars", default.get("max_chars", 8000)),
                    "max_chars", 50, 100000, whole=True)
        ),
        dimensions=None
        if dimensions is None
        else int(_number(dimensions, "dimensions", 1, 65536, whole=True)),
        chunk_chars=chunk_chars,
        chunk_overlap=chunk_overlap,
        query_task=task,
        ann=ann,
        ann_min_chunks=int(
            _number(file.get("ann_min_chunks", vecindex.ANN_MIN_CHUNKS),
                    "ann_min_chunks", 1, 10**9, whole=True)
        ),
        chunk_filter=_flag(file.get("chunk_filter", True), "chunk_filter"),
        min_chunk_chars=int(
            _number(file.get("min_chunk_chars", semantic_filter.DEFAULT_MIN_CHARS),
                    "min_chunk_chars", 0, 100000, whole=True)
        ),
        api_key_file=str(key_path),
        api_key_source=key_source,
        api_key=api_key,
    )  # fmt: skip
    if _TASK_OVERRIDE is not None:
        cfg = dataclasses.replace(cfg, query_task=_TASK_OVERRIDE[0])
    return cfg


# ---- embedders --------------------------------------------------------------------


def _scrub(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the bearer key to another host: refuse them."""

    def redirect_request(self, *args, **kwargs):
        return None


class _RateLimited(Exception):
    def __init__(self, error: ResearchError, wait: str | None):
        self.error, self.wait = error, wait


def _retry_wait(header: str | None, attempt: int) -> float:
    """Seconds to wait before retry `attempt` (0-based): `Retry-After`, else
    1, 2, 4, 8 ...; never more than `RETRY_MAX_WAIT`."""
    try:
        seconds = float(header) if header else 2.0**attempt
    except ValueError:
        seconds = 2.0**attempt
    if not math.isfinite(seconds) or seconds < 0:
        seconds = 2.0**attempt
    seconds = min(seconds, RETRY_MAX_WAIT)
    return int(seconds) if seconds == int(seconds) else seconds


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
        """One request; an HTTP 429 is retried with backoff (`Retry-After`)."""
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                return self._once(texts)
            except _RateLimited as limited:
                if attempt == RATE_LIMIT_RETRIES:
                    raise limited.error from None
                _sleep(_retry_wait(limited.wait, attempt))
        raise AssertionError("unreachable")  # pragma: no cover

    def _once(self, texts: list[str]) -> list[list[float]]:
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
            retry_after = error.headers.get("Retry-After") if error.headers else None
            error.close()
            hint = (
                "check the API key (EXPNOTE_EMBEDDING_API_KEY, the key file "
                f"{cfg.api_key_file or KEY_FILE_NAME}"
                + (f" or {cfg.api_key_env}" if cfg.api_key_env else "")
                + ")"
                if error.code in (401, 403)
                else None
            )
            failure = unavailable(
                f"the embedding endpoint answered HTTP {error.code}",
                remediation=hint,
                retryable=error.code >= 500 or error.code == 429,
            )
            if error.code == 429:
                raise _RateLimited(failure, retry_after) from None
            raise failure from None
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
            if cfg.dimensions and len(vector) > cfg.dimensions:
                # Matryoshka: a provider that ignores `dimensions` still gave a
                # vector whose first numbers are the shorter embedding.
                vector = vector[: cfg.dimensions]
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


# Sentence, line and paragraph ends: where a window may be cut. The class holds
# the full-width full stop, exclamation, question and semicolon marks (written
# as escapes: they are punctuation to split on, not text) beside the ASCII ones.
_ATOM = re.compile(r"(?<=\n)|(?<=[\u3002\uff01\uff1f!?\uff1b;])|(?<=\.\s)")


def split_windows(text: str, size: int, overlap: int) -> list[str]:
    """`text` as windows of at most `size` characters, cut at line and
    sentence ends, each repeating up to `overlap` characters of the one before
    (whole sentences when they fit, else the tail of the last one). Pure and
    deterministic; nothing is dropped."""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    atoms: list[str] = []
    for atom in _ATOM.split(text):
        while len(atom) > size:
            atoms.append(atom[:size])
            atom = atom[size:]
        if atom:
            atoms.append(atom)
    windows: list[str] = []
    current: list[str] = []
    length = 0
    for atom in atoms:
        if current and length + len(atom) > size:
            windows.append("".join(current).strip())
            keep: list[str] = []
            kept = 0
            for earlier in reversed(current):
                grown = kept + len(earlier)
                if grown > overlap or grown + len(atom) > size:
                    break
                keep.insert(0, earlier)
                kept += len(earlier)
            if not keep and overlap:
                tail = current[-1][-overlap:]
                cut = next((i for i, c in enumerate(tail) if c.isspace()), -1)
                tail = tail[cut + 1 :] if 0 <= cut < len(tail) - 1 else tail
                if len(tail) + len(atom) <= size and tail.strip():
                    keep, kept = [tail], len(tail)
            current, length = keep, kept
        current.append(atom)
        length += len(atom)
    if current:
        windows.append("".join(current).strip())
    return [w for w in windows if w]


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
    return collect_with_stats(view, xpath, cfg)[0]


def collect_with_stats(
    view, xpath: Path | None, cfg: SemanticConfig
) -> tuple[list[Chunk], dict[str, dict[str, int]]]:
    """The chunks of `collect_chunks`, and per namespace what the filters took
    out (`{ns: {"chunks": n, "chars": c}}`, against the unfiltered corpus).

    With `chunk_filter` on, numeric table rows and numeric dumps are cut from
    the text first (a chunk that was cut and has fewer than `min_chunk_chars`
    letters left is not embedded) and each run is one composed chunk (see
    `semantic_filter.split_run`) instead of one chunk per field.
    """
    chunks: dict[str, Chunk] = {}
    lost: dict[str, dict[str, int]] = {}
    size = min(cfg.chunk_chars, cfg.max_chars)
    flt = cfg.chunk_filter

    def pieces(section, title, body, heading):
        windows = (
            [body]
            if len(body) <= size
            else split_windows(body, size, cfg.chunk_overlap)
        )
        for number, window in enumerate(windows):
            part = section if number == 0 else f"{section}~{number + 1}"
            head = f"{title} — {heading}" if number and heading else title
            yield part, _embed_text(head, window, cfg)

    def measure(title, body, heading="") -> tuple[int, int]:
        texts = [t for _, t in pieces("", title, body, heading)] if body.strip() else []
        return len(texts), sum(map(len, texts))

    def emit(ns, ref, path, section, title, body, heading="") -> tuple[int, int]:
        count = size_ = 0
        if not body.strip():
            return 0, 0
        for part, text in pieces(section, title, body, heading):
            key = chunk_key(ns, ref, path, part)
            if key in chunks:
                continue
            chunks[key] = Chunk(
                key, ns, ref, path, part, title, text, sha256_text(text)
            )
            count += 1
            size_ += len(text)
        return count, size_

    def process(ns, ref, path, section, title, body, heading=""):
        """Emit one body; `(unfiltered, emitted)` as (chunks, chars) pairs."""
        trimmed = semantic_filter.strip_numeric(body) if flt else body
        if trimmed == body:
            kept = emit(ns, ref, path, section, title, body, heading)
            return kept, kept
        raw = measure(title, body, heading)
        if semantic_filter.meaningful_chars(trimmed) < cfg.min_chunk_chars:
            return raw, (0, 0)
        return raw, emit(ns, ref, path, section, title, trimmed, heading)

    def lose(ns, raw, kept) -> None:
        entry = lost.setdefault(ns, {"chunks": 0, "chars": 0})
        entry["chunks"] += raw[0] - kept[0]
        entry["chars"] += raw[1] - kept[1]

    def add(ns, ref, path, section, title, body, heading=""):
        lose(ns, *process(ns, ref, path, section, title, body, heading))

    def add_run(ns, ref, rows):
        rows = sorted(rows, key=lambda r: r["id"])
        head = rows[0]
        path, title = head["source"], head["title"]
        owners: dict[str, list] = {}  # field -> its rows (a long run is split)
        if len(rows) > 1:
            current, after = None, 0
            for row in rows[1:]:
                name = semantic_filter.field_heading(
                    row["body"].split("\n", 1)[0], after
                )
                if name:
                    current, after = name, semantic_filter.FIELDS.index(name) + 1
                if current:
                    owners.setdefault(current, []).append(row)
        parts = semantic_filter.split_run(
            "\n".join(r["body"] for r in rows), frozenset(owners) or None
        )
        raw = [0, 0]
        for row in rows:
            n, c = measure(title, row["body"])
            raw[0] += n
            raw[1] += c
        kept = list(emit(ns, ref, path, head["section"], title, parts.compact))
        extra = [
            process(ns, ref, path, row["section"], title, row["body"])[1]
            for name in semantic_filter.FIELDS
            if name in parts.long_fields
            for row in owners[name]
        ]
        if parts.long_meta:
            extra.append(
                emit(
                    ns, ref, path, owners["metadata"][0]["section"], title,
                    parts.long_meta,
                )  # fmt: skip
            )
        for n, c in extra:
            kept[0] += n
            kept[1] += c
        lose(ns, raw, kept)

    for entry in vault_notes(view):
        for part in ref_text.chunks(entry.note.body):
            add(
                entry.ns, entry.ref, entry.rel, part["section"], entry.note.stem,
                part["text"], part["heading"],
            )  # fmt: skip
    if xpath is not None:
        conn = xsearch.open_reader(xpath)
        try:
            cursor = conn.execute(
                "SELECT id, ns, ref, section, title, source, body FROM xdocs "
                "ORDER BY ns, ref, section, id"
            )
            for (ns, ref), group in itertools.groupby(
                cursor, key=lambda r: (r["ns"], r["ref"])
            ):
                if flt and ns == "run":
                    add_run(ns, ref, list(group))
                    continue
                for row in group:
                    add(
                        ns, ref, row["source"], row["section"], row["title"],
                        row["body"],
                    )  # fmt: skip
        finally:
            conn.close()
    return list(chunks.values()), lost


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


def _breakdown(
    chunks: list[Chunk], embed: list[Chunk], lost: dict, cfg: SemanticConfig
) -> dict:
    """Per namespace what the corpus holds, what a build would send and what the
    filters took out (sorted by namespace: deterministic)."""
    blank = {
        "chunks": 0, "chars": 0, "toEmbed": 0, "estimatedChars": 0,
        "filteredChunks": 0, "filteredChars": 0,
    }  # fmt: skip
    rows: dict[str, dict[str, int]] = {}
    for chunk in chunks:
        row = rows.setdefault(chunk.ns, dict(blank))
        row["chunks"] += 1
        row["chars"] += len(chunk.text)
    for chunk in embed:
        rows[chunk.ns]["toEmbed"] += 1
        rows[chunk.ns]["estimatedChars"] += len(chunk.text)
    for ns, cut in lost.items():
        row = rows.setdefault(ns, dict(blank))
        row["filteredChunks"] = cut["chunks"]
        row["filteredChars"] = cut["chars"]
    return {
        "byNamespace": {ns: rows[ns] for ns in sorted(rows)},
        "filtered": {
            "enabled": cfg.chunk_filter,
            "chunks": sum(r["filteredChunks"] for r in rows.values()),
            "chars": sum(r["filteredChars"] for r in rows.values()),
        },
    }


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
        chunks, lost = collect_with_stats(view, state.path, cfg)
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
        data |= _breakdown(chunks, embed_chunks, lost, cfg)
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
        warnings = list(state.warnings)
        if embed_chunks or pruned or rebuild or info is None:
            data["ann"] = _write(
                path, pid, cfg, chunks, embed_chunks, vectors, dims or 0, info,
                bool(rebuild), warnings,
            )  # fmt: skip
        else:
            data["ann"] = _refresh_ann(path, cfg, info, len(chunks), warnings)
    return data, warnings


def _ann_wanted(cfg: SemanticConfig, total: int) -> tuple[bool, str | None]:
    """Whether to keep an ANN file for `total` chunks, else the reason why not."""
    if cfg.ann == "off":
        return False, "ann = off"
    if total < cfg.ann_min_chunks:
        return False, "below ann_min_chunks"
    if vecindex.usearch_module() is None or vecindex.numpy_module() is None:
        return False, "usearch is not installed (pip install 'expnote[semantic-ann]')"
    return True, None


def _ann_failed(error: Exception, warnings: list[dict]) -> dict:
    name = type(error).__name__
    warnings.append(
        {
            "code": "ANN_BUILD_FAILED",
            "message": f"the ANN file was not built ({name}); searches use the "
            "exact path (a build tries again)",
        }
    )
    return {"built": None, "reason": f"failed ({name})"}


def _refresh_ann(
    path: Path, cfg: SemanticConfig, info: IndexInfo, total: int, warnings: list[dict]
) -> dict:
    """Nothing was embedded: make the graph of the current file if it is wanted
    and missing, drop the stale ones."""
    wanted, reason = _ann_wanted(cfg, total)
    build_id = info.meta.get("build_id")
    if not wanted or not build_id:
        vecindex.remove_ann(path)
        return {"built": None, "reason": reason or "the index predates build ids"}
    target = vecindex.ann_name(path, build_id)
    if target.is_file():
        vecindex.remove_ann(path, keep=target)
        return {"built": "kept", "backend": "usearch"}
    tmp = target.with_name(target.name + ".building")
    vecindex.remove_ann(path)
    conn = xsearch.open_reader(path)
    try:
        mode = vecindex.build_ann(tmp, conn, info.dims)
        os.replace(tmp, target)
    except Exception as error:  # noqa: BLE001  (derived data: never fatal)
        with contextlib.suppress(OSError):
            os.remove(tmp)
        return _ann_failed(error, warnings)
    finally:
        conn.close()
    return {"built": mode, "backend": "usearch"}


def _write(
    path: Path, pid: str, cfg: SemanticConfig, chunks: list[Chunk],
    embedded: list[Chunk], vectors: list[bytes], dims: int, info: IndexInfo | None,
    rebuild: bool, warnings: list[dict],
) -> dict:  # fmt: skip
    """A new file beside the old one, moved into place atomically.

    Rows keep their `rowid` while their chunk is unchanged (a changed chunk gets
    a new one), which is what lets the ANN graph be updated instead of rebuilt.
    The graph is written under the new build id before the file is replaced, so
    a crash leaves either the old pair or the new file with no usable graph.
    """
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    fresh = {c.key: v for c, v in zip(embedded, vectors, strict=True)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".building")
    _remove(tmp)
    build_id = uuid.uuid4().hex[:12]
    ann_tmp = path.with_name(f"{path.stem}.{build_id}.ann.building")
    ann_new = vecindex.ann_name(path, build_id)
    conn = sqlite3.connect(tmp)
    ann_info: dict = {"built": None, "reason": ""}
    try:
        conn.executescript(DDL)
        old_rows: dict[str, tuple] = {}
        next_rowid = 1
        if info is not None and not rebuild:
            reader = xsearch.open_reader(path)
            try:
                old_rows = {
                    r[0]: (r[1], r[2], r[3])
                    for r in reader.execute(
                        "SELECT chunk_key, vector, updated_at, rowid FROM embeddings"
                    )
                }
                next_rowid = (
                    reader.execute("SELECT MAX(rowid) FROM embeddings").fetchone()[0]
                    or 0
                ) + 1
            finally:
                reader.close()
        rows, added, kept_ids = [], [], set()
        for chunk in chunks:
            if chunk.key in fresh:
                rowid, vector, stamp = next_rowid, fresh[chunk.key], now
                next_rowid += 1
                added.append(rowid)
            else:
                vector, stamp, rowid = old_rows[chunk.key]
                kept_ids.add(rowid)
            rows.append(
                (rowid, chunk.key, chunk.ns, chunk.ref, chunk.path, chunk.section,
                 chunk.title, chunk.sha, vector, stamp)
            )  # fmt: skip
        removed = sorted({v[2] for v in old_rows.values()} - kept_ids)
        conn.executemany(
            "INSERT INTO embeddings(rowid, chunk_key, ns, ref, path, section, title, "
            "text_sha256, vector, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        meta = {
            "semantic_schema": str(SEMANTIC_SCHEMA),
            "project_id": pid,
            "provider": cfg.provider,
            "model": cfg.model,
            "dimensions": str(dims),
            "built_at": now,
            "source_stamp": corpus_stamp(chunks),
            "build_id": build_id,
        }
        conn.executemany("INSERT INTO meta VALUES(?,?)", meta.items())
        conn.commit()
        wanted, reason = _ann_wanted(cfg, len(chunks))
        if wanted:
            old_ann = (
                vecindex.ann_name(path, info.meta["build_id"])
                if info is not None and not rebuild and info.meta.get("build_id")
                else None
            )
            try:
                mode = vecindex.build_ann(
                    ann_tmp, conn, dims, old=old_ann, removed=removed, added=added
                )
                os.replace(ann_tmp, ann_new)
                ann_info = {"built": mode, "backend": "usearch"}
            except Exception as error:  # noqa: BLE001  (derived data: never fatal)
                with contextlib.suppress(OSError):
                    os.remove(ann_tmp)
                ann_info = _ann_failed(error, warnings)
        else:
            ann_info = {"built": None, "reason": reason}
    except BaseException:
        conn.close()
        _remove(tmp)
        for stray in (ann_tmp, ann_new):
            with contextlib.suppress(OSError):
                os.remove(stray)
        raise
    conn.close()
    for suffix in ("-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(str(path) + suffix)
    os.replace(tmp, path)
    vecindex.remove_ann(path, keep=ann_new if ann_new.is_file() else None)
    vecindex.drop_cache()
    return ann_info


def clear_semantic(project_id: str) -> dict:
    path = semantic_path(project_id)
    existed = path.is_file()
    with xsearch._lock(xsearch.xsearch_dir(project_id), LOCK_NAME):
        _remove(path)
        _remove(path.with_name(path.name + ".building"))
        _remove(query_cache_path(project_id))
        vecindex.remove_ann(path)
    vecindex.drop_cache()
    _QUERY_MEM.clear()
    return {"cleared": existed, "path": str(path)}


def semantic_stats(view, cfg: SemanticConfig) -> dict:
    pid = view.project_id
    info = read_index(pid)
    data = {
        **cfg.public(),
        "path": str(semantic_path(pid)),
        "built": info is not None,
        "vectorBackend": vector_backend(cfg, info),
    }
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
    return vecindex.numpy_module()


def score_blobs(query: bytes, blobs: list[bytes], dims: int) -> list[float]:
    """Cosine similarities (the vectors are unit length): one dot product each."""
    np = _numpy()
    if np is not None and blobs:
        matrix = np.frombuffer(b"".join(blobs), dtype="<f4").reshape(len(blobs), dims)
        return (matrix @ np.frombuffer(query, dtype="<f4")).tolist()
    q = _unpack(query)
    return [vecindex._sumprod(q, _unpack(blob)) for blob in blobs]


def query_cache_path(project_id: str) -> Path:
    return xsearch.xsearch_dir(project_id) / QUERY_CACHE_NAME


def format_query(cfg: SemanticConfig, query: str) -> str:
    """The text sent for a query: the model's instruction, then the query
    (documents are embedded as they are)."""
    return f"Instruct: {cfg.query_task}\nQuery: {query}" if cfg.query_task else query


def _cache_get(path: Path, key: str, width: int) -> bytes | None:
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT vector FROM q WHERE key = ?", (key,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return bytes(row[0]) if row is not None and len(row[0]) == width else None


def _cache_put(path: Path, key: str, blob: bytes) -> None:
    """Remember a query vector under its hash (never the text); bounded."""
    try:
        conn = sqlite3.connect(path, timeout=5)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS q(key TEXT PRIMARY KEY, vector BLOB NOT "
                "NULL, used_at REAL NOT NULL)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO q VALUES(?,?,?)", (key, blob, time.time())
            )
            conn.execute(
                "DELETE FROM q WHERE rowid NOT IN "
                "(SELECT rowid FROM q ORDER BY used_at DESC, rowid DESC LIMIT ?)",
                (QUERY_CACHE_MAX,),
            )
            conn.commit()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass  # a cache: a read-only disk only costs another request


def embed_query(
    project_id: str, cfg: SemanticConfig, query: str, dims: int, embedder=None
) -> bytes:
    """The unit vector of a query: from the cache of earlier identical queries
    (same provider, model, width and instruction), else one embedding request."""
    text = format_query(cfg, query[: cfg.max_chars])
    key = hashlib.sha256(
        json.dumps([cfg.provider, cfg.model, dims, text], ensure_ascii=False).encode()
    ).hexdigest()
    blob = _QUERY_MEM.get(key)
    path = query_cache_path(project_id)
    if blob is None:
        blob = _cache_get(path, key, dims * 4)
    if blob is None:
        [blob] = embed_texts(embedder or make_embedder(cfg), cfg, [text], dims)
        _cache_put(path, key, blob)
    if len(_QUERY_MEM) >= 64:
        _QUERY_MEM.pop(next(iter(_QUERY_MEM)))
    _QUERY_MEM[key] = blob
    return blob


def vector_backend(cfg: SemanticConfig, info: IndexInfo | None) -> dict:
    """Which ranking the next query uses, and the state of the ANN file."""
    exact = vecindex.exact_backend()
    ann = None
    if info is not None and cfg.ann != "off":
        build_id = info.meta.get("build_id")
        path = vecindex.ann_name(info.path, build_id) if build_id else None
        if path is not None and path.is_file():
            ann = {"chunks": None, "sizeBytes": path.stat().st_size}
            opened = vecindex.open_ann(info.path, build_id, info.dims)
            if opened is None:
                ann = None
            else:
                ann["chunks"] = len(opened)
    return {
        "active": "usearch" if ann is not None else exact,
        "exact": exact,
        "ann": ann,
        "annAvailable": vecindex.ann_backend() is not None,
        "annMinChunks": cfg.ann_min_chunks,
        "annMode": cfg.ann,
    }


def _ranked_rows(reader, info: IndexInfo, cfg: SemanticConfig, vector: bytes, allowed):
    """`[(score, row)]` best first for the namespaces `allowed`: the ANN graph
    when there is one (the exact path for a namespace too rare among the
    nearest vectors), else the exact matrix."""
    pairs = None
    ann = (
        vecindex.open_ann(info.path, info.meta.get("build_id"), info.dims)
        if cfg.ann != "off"
        else None
    )
    if ann is not None:
        pairs = _ann_pairs(reader, ann, vector, allowed)
    if pairs is None:
        store = vecindex.cached_exact(
            info.path, info.dims, xsearch.open_reader,
            frozenset(allowed) if ann is not None else None,
        )  # fmt: skip
        pairs = store.top(vector, set(allowed), vecindex.CANDIDATES)
    return _rows_of(reader, pairs)


def _ann_pairs(reader, ann, vector: bytes, allowed) -> list | None:
    """ANN candidates filtered to `allowed`; None when too few survive."""
    want = vecindex.CANDIDATES
    asked = min(len(ann), want)
    found = ann.search(vector, asked)
    if not asked or len(found) < asked:
        return None  # an incomplete answer (duplicates can cut the walk short)
    kept = []
    for start in range(0, len(found), 500):
        part = found[start : start + 500]
        marks = ",".join("?" * len(part))
        ns_of = dict(
            reader.execute(
                f"SELECT rowid, ns FROM embeddings WHERE rowid IN ({marks})",
                [rowid for _, rowid in part],
            )
        )
        kept += [(sc, rid) for sc, rid in part if ns_of.get(rid) in allowed]
    if asked == len(ann) or len(kept) >= want // 4:
        return kept[:want]  # the whole index was ranked, or enough survived
    return None  # a namespace this rare among the nearest: rank its own rows


def _rows_of(reader, pairs: list[tuple[float, int]]) -> list[tuple[float, object]]:
    scores = dict((rowid, score) for score, rowid in pairs)
    rows = []
    ids = sorted(scores)
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        marks = ",".join("?" * len(part))
        rows += reader.execute(
            "SELECT rowid, ns, ref, path, section FROM embeddings "
            f"WHERE rowid IN ({marks})",
            part,
        ).fetchall()
    ranked = [(scores[row["rowid"]], row) for row in rows]
    ranked.sort(
        key=lambda sr: (-round(sr[0], 6), sr[1]["ns"], sr[1]["ref"],
                        sr[1]["path"] or "", sr[1]["section"])
    )  # fmt: skip
    return ranked[: vecindex.CANDIDATES]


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
    vector = embed_query(view.project_id, cfg, query, info.dims, embedder)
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
    reader = xsearch.open_reader(info.path)
    try:
        ranked = _ranked_rows(reader, info, cfg, vector, allowed)
    finally:
        reader.close()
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
    window = re.compile(r"~\d+$")  # a later window of a long section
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
                part = parts.get(window.sub("", row["section"]))
                if part is None:
                    continue
                line, text = xsearch.first_match(
                    part["text"], part["start"] + entry.offset, terms
                )
                snippet = ref_text.one_line(text, xsearch.SNIPPET_LIMIT)
                hit = {
                    "ns": entry.ns, "ref": entry.ref, "kind": entry.raw_type,
                    "status": entry.status, "title": entry.note.stem,
                    "section": window.sub("", row["section"]),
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
                    sql,
                    [row["ns"], row["ref"], window.sub("", row["section"]), *params],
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

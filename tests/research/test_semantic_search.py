# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Phase 7: optional pluggable semantic search (`index semantic`, `search --mode`).

Every embedding request goes to a stdlib HTTP server on 127.0.0.1 that hashes
words into a tiny vector space (a few words share one dimension, so a query for
"payoff" finds text about a "reward" that lexical search cannot). No external
network, placeholder text only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import types
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from readkit import data, invoke, payload, run, touch_later
from test_xsearch_brief_read_links import (
    LEGACY_TABLE,
    make_legacy,
    tree_state,
    world,  # noqa: F401
)

from expnote.research import semantic, vecindex, xsearch
from expnote.research.annotation_store import store_path
from expnote.research.errors import ResearchError
from expnote.workspace import config_home, data_home

SECRET = "sk-test-secret-0123456789"
DIMS = 32
SYNONYMS = {"reward", "bonus", "payoff", "incentive"}
ENV_NAMES = (
    "EXPNOTE_EMBEDDING_ENABLED", "EXPNOTE_EMBEDDING_PROVIDER",
    "EXPNOTE_EMBEDDING_MODEL", "EXPNOTE_EMBEDDING_BASE_URL",
    "EXPNOTE_EMBEDDING_API_KEY", "EMBEDDING_PROVIDER", "EMBEDDING_MODEL",
    "EMBEDDING_BASE_URL", "EMBEDDING_API_KEY", "DASHSCOPE_API_KEY",
    "OPENAI_API_KEY", "http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
    "all_proxy", "ALL_PROXY",
)  # fmt: skip


def vector_of(text: str) -> list[float]:
    vec = [0.0] * DIMS
    for token in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", text.lower()):
        slot = 0 if token in SYNONYMS else 1 + zlib.crc32(token.encode()) % (DIMS - 1)
        vec[slot] += 1.0
    return vec if any(vec) else [1.0] + [0.0] * (DIMS - 1)


class EmbedServer:
    """A mock OpenAI-style `/v1/embeddings` endpoint that records its calls."""

    def __init__(self):
        self.calls: list[dict] = []
        self.status = 200
        self.script: list[int] = []  # statuses answered first, in order
        self.retry_after: int | None = None
        self.pad = 0
        self.delay = 0.0
        self.shape = "ok"  # ok | short | nan | wobble | huge
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}")
                owner.calls.append(
                    {
                        "path": self.path,
                        "auth": self.headers.get("Authorization"),
                        "model": body.get("model"),
                        "inputs": body.get("input"),
                        "dimensions": body.get("dimensions"),
                    }
                )
                if owner.delay:
                    time.sleep(owner.delay)
                status = owner.script.pop(0) if owner.script else owner.status
                if status != 200:
                    self.send_response(status)
                    if status == 429 and owner.retry_after is not None:
                        self.send_header("Retry-After", str(owner.retry_after))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                texts = body["input"]
                vectors = [vector_of(t) for t in texts]
                if owner.pad:  # a provider that ignores `dimensions`
                    vectors = [v + [0.5] * owner.pad for v in vectors]
                if owner.shape == "short":
                    vectors = vectors[:-1]
                elif owner.shape == "nan":
                    vectors[0][0] = float("nan")
                elif owner.shape == "wobble" and len(owner.calls) > 1:
                    vectors = [v[:-1] for v in vectors]
                data_ = [{"index": i, "embedding": v} for i, v in enumerate(vectors)]
                if owner.shape == "reversed":
                    data_.reverse()
                raw = json.dumps({"data": data_}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def embedded(self) -> int:
        return sum(len(c["inputs"]) for c in self.calls if c["inputs"])

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture(autouse=True)
def _clean_embedding_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    semantic._QUERY_MEM.clear()  # process-wide caches must not leak between tests
    vecindex.drop_cache()
    vecindex._ANN.clear()


@pytest.fixture
def server():
    srv = EmbedServer()
    yield srv
    srv.close()


@pytest.fixture
def on(server, monkeypatch):
    """Semantic search enabled and pointed at the mock server."""
    monkeypatch.setenv("EXPNOTE_EMBEDDING_ENABLED", "1")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "openai_compat")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_BASE_URL", server.base)
    monkeypatch.setenv("EXPNOTE_EMBEDDING_MODEL", "mock-embed")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_API_KEY", SECRET)
    return server


def write_config(text: str) -> Path:
    path = semantic.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def build(*extra):
    return data("index", "semantic", "build", *extra)


def hit_refs(out) -> list[tuple[str, str]]:
    return [(h["ns"], h["ref"]) for h in out["data"]["hits"]]


# ---- configuration ----------------------------------------------------------------


def test_semantic_search_is_off_by_default():
    cfg = semantic.resolve_config()
    assert cfg.enabled is False and cfg.provider == "openai_compat"
    assert cfg.api_key == "" and not cfg.public()["hasApiKey"]


def test_file_and_environment_precedence(monkeypatch):
    write_config(
        'enabled = true\nprovider = "qwen"\nmodel = "file-model"\n'
        'base_url = "https://file.example/v1"\nbatch_size = 7\n'
    )
    cfg = semantic.resolve_config()
    assert (cfg.enabled, cfg.provider, cfg.model) == (True, "qwen", "file-model")
    assert cfg.base_url == "https://file.example/v1" and cfg.batch_size == 7
    # Generic EMBEDDING_* beat the file; EXPNOTE_EMBEDDING_* beat both.
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("EMBEDDING_MODEL", "generic-model")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://generic.example/v1/")
    monkeypatch.setenv("EMBEDDING_API_KEY", "generic-key")
    cfg = semantic.resolve_config()
    assert (cfg.provider, cfg.model) == ("openai", "generic-model")
    assert cfg.base_url == "https://generic.example/v1" and cfg.api_key == "generic-key"
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_MODEL", "own-model")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_API_KEY", "own-key")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_ENABLED", "0")
    cfg = semantic.resolve_config()
    assert (cfg.enabled, cfg.provider, cfg.model) == (False, "ollama", "own-model")
    assert cfg.base_url == "http://127.0.0.1:1/v1" and cfg.api_key == "own-key"
    # A flag beats everything.
    cfg = semantic.resolve_config(provider="qwen", model="flag-model")
    assert (cfg.provider, cfg.model) == ("qwen", "flag-model")


def test_provider_defaults_and_key_env_name(monkeypatch):
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "ds-key")
    cfg = semantic.resolve_config()
    assert cfg.model == "text-embedding-v3" and cfg.batch_size == 10
    assert cfg.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert cfg.api_key == "ds-key" and cfg.api_key_env == "DASHSCOPE_API_KEY"
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-key")
    cfg = semantic.resolve_config()
    assert cfg.base_url == "https://api.openai.com/v1" and cfg.api_key == "oa-key"
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "ollama")
    cfg = semantic.resolve_config()
    assert cfg.base_url == "http://127.0.0.1:11434/v1" and cfg.api_key == ""
    write_config('api_key_env = "MY_EMBED_KEY"\n')
    monkeypatch.setenv("MY_EMBED_KEY", "custom-key")
    assert semantic.resolve_config().api_key == "custom-key"


def test_corrupt_config_fails_closed_and_is_never_rewritten():
    path = write_config("enabled = [unclosed\n")
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert caught.value.code == "CONFIG_INVALID"
    out = run("index", "semantic", "stats")
    assert out["ok"] is False and out["error"]["code"] == "CONFIG_INVALID"
    assert out["_exit"] == 6
    assert path.read_text(encoding="utf-8") == "enabled = [unclosed\n"


@pytest.mark.parametrize(
    "text",
    [
        "enabled = 3\n",
        'provider = "nonsense"\n',
        'unknown_key = "x"\n',
        'api_key = "sk-in-the-file"\n',
        "batch_size = 0\n",
        "timeout_seconds = true\n",
        'api_key_env = "not a name"\n',
        "dimensions = -4\n",
    ],
)
def test_invalid_config_values_are_refused(text):
    write_config(text)
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert caught.value.code == "CONFIG_INVALID"
    assert "sk-in-the-file" not in caught.value.message


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.org/v1",
        "http:///v1",
        "https://",
        "https://user:pw@example.org/v1",
        "https://example.org/v1?key=abc",
        "example.org/v1",
        "http://exa mple.org",
        "http://host:99999/v1",
    ],
)
def test_unsafe_base_urls_are_refused(url, monkeypatch):
    monkeypatch.setenv("EXPNOTE_EMBEDDING_BASE_URL", url)
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert caught.value.code == "CONFIG_INVALID"
    assert "pw" not in caught.value.message
    write_config(f'base_url = "{url}"\n')
    monkeypatch.delenv("EXPNOTE_EMBEDDING_BASE_URL")
    with pytest.raises(ResearchError):
        semantic.resolve_config()


def test_the_key_is_never_sent_in_clear_to_a_remote_http_host(monkeypatch):
    monkeypatch.setenv("EXPNOTE_EMBEDDING_BASE_URL", "http://remote.example/v1")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_MODEL", "m")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_API_KEY", SECRET)
    with pytest.raises(ResearchError) as caught:
        semantic.make_embedder(semantic.resolve_config())
    assert caught.value.code == "CONFIG_INVALID" and SECRET not in caught.value.message


def test_config_repr_and_public_view_hide_the_key(on):
    cfg = semantic.resolve_config()
    assert SECRET not in repr(cfg) and SECRET not in json.dumps(cfg.public())
    assert cfg.public()["hasApiKey"] is True


# ---- the API embedder -------------------------------------------------------------


def test_the_embedder_posts_openai_style_and_normalises(on):
    cfg = semantic.resolve_config()
    [blob] = semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["payoff"])
    vec = semantic._unpack(blob)
    assert len(vec) == DIMS and abs(sum(x * x for x in vec) - 1.0) < 1e-6
    call = on.calls[0]
    assert call["path"] == "/v1/embeddings" and call["model"] == "mock-embed"
    assert call["auth"] == f"Bearer {SECRET}" and call["inputs"] == ["payoff"]


def test_no_authorization_header_without_a_key(on, monkeypatch):
    monkeypatch.delenv("EXPNOTE_EMBEDDING_API_KEY")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "ollama")
    cfg = semantic.resolve_config()
    semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert on.calls[0]["auth"] is None


def test_batches_follow_batch_size_and_index_order_is_honoured(on):
    write_config("batch_size = 2\n")
    on.shape = "reversed"
    cfg = semantic.resolve_config()
    texts = ["alpha", "beta", "gamma", "delta", "epsilon"]
    blobs = semantic.embed_texts(semantic.make_embedder(cfg), cfg, texts)
    assert [len(c["inputs"]) for c in on.calls] == [2, 2, 1]
    assert len(blobs) == 5
    for text, blob in zip(texts, blobs, strict=True):
        want = vector_of(text)
        norm = sum(x * x for x in want) ** 0.5
        got = semantic._unpack(blob)
        assert all(abs(g - w / norm) < 1e-5 for g, w in zip(got, want, strict=True))


@pytest.mark.parametrize("shape", ["short", "nan", "wobble"])
def test_bad_responses_are_refused(on, shape):
    write_config("batch_size = 1\n")
    on.shape = shape
    cfg = semantic.resolve_config()
    with pytest.raises(ResearchError) as caught:
        semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a b", "c d"])
    assert caught.value.code == "SEMANTIC_UNAVAILABLE"
    assert SECRET not in caught.value.message


def test_http_errors_and_timeouts_are_structured_and_redacted(on):
    on.status = 401
    cfg = semantic.resolve_config()
    with pytest.raises(ResearchError) as caught:
        semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    error = caught.value
    assert error.code == "SEMANTIC_UNAVAILABLE" and "401" in error.message
    assert SECRET not in error.message and SECRET not in (error.remediation or "")
    on.status, on.delay = 200, 2.5
    write_config("timeout_seconds = 1\n")
    cfg = semantic.resolve_config()
    started = time.monotonic()
    with pytest.raises(ResearchError) as caught:
        semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert time.monotonic() - started < 2.4 and caught.value.retryable
    assert caught.value.code == "SEMANTIC_UNAVAILABLE"


def test_redirects_are_not_followed(on, monkeypatch):
    class Redirect(BaseHTTPRequestHandler):
        hits: list[str] = []

        def log_message(self, *args):
            pass

        def do_POST(self):
            Redirect.hits.append(self.headers.get("Authorization") or "")
            self.send_response(307)
            self.send_header("Location", f"{on.base}/embeddings")
            self.send_header("Content-Length", "0")
            self.end_headers()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv(
            "EXPNOTE_EMBEDDING_BASE_URL", f"http://127.0.0.1:{httpd.server_port}/v1"
        )
        cfg = semantic.resolve_config()
        with pytest.raises(ResearchError) as caught:
            semantic.make_embedder(cfg).embed(["a"])
        assert "307" in caught.value.message and on.calls == []
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_oversized_responses_are_cut_off(on, monkeypatch):
    monkeypatch.setattr(semantic, "MAX_RESPONSE_BYTES", 100)
    cfg = semantic.resolve_config()
    with pytest.raises(ResearchError) as caught:
        semantic.make_embedder(cfg).embed(["a"])
    assert "too large" in caught.value.message


# ---- cache location ---------------------------------------------------------------


def test_the_cache_lives_beside_xsearch_outside_the_project_state(world, on):
    from expnote.research.writeback import project_state_dir

    out = build()
    path = Path(out["path"])
    assert path == xsearch.xsearch_dir("mockid") / "semantic.sqlite"
    assert path.parent == xsearch.xsearch_path("mockid").parent
    assert not path.is_relative_to(project_state_dir("mockid"))
    assert path.is_relative_to(data_home())
    import sqlite3

    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        cols = [r[1] for r in conn.execute("PRAGMA table_info(embeddings)")]
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    finally:
        conn.close()
    assert {"meta", "embeddings"} <= tables
    assert cols == [
        "chunk_key", "ns", "ref", "path", "section", "title", "text_sha256",
        "vector", "updated_at",
    ]  # fmt: skip
    assert {
        "semantic_schema", "project_id", "provider", "model", "dimensions",
        "built_at", "source_stamp",
    } <= set(meta)  # fmt: skip
    assert meta["provider"] == "openai_compat" and meta["dimensions"] == str(DIMS)


# ---- build: dry run and incremental ----------------------------------------------


def test_disabled_build_is_refused_before_any_request(world, server, monkeypatch):
    monkeypatch.setenv("EXPNOTE_EMBEDDING_BASE_URL", server.base)
    monkeypatch.setenv("EXPNOTE_EMBEDDING_MODEL", "mock-embed")
    out = run("index", "semantic", "build")
    assert out["ok"] is False and out["error"]["code"] == "SEMANTIC_UNAVAILABLE"
    assert out["_exit"] == 6 and server.calls == []
    assert not semantic.semantic_path("mockid").exists()


def test_dry_run_makes_no_request_and_writes_no_cache(world, on):
    out = build("--dry-run")
    assert out["dryRun"] is True and out["provider"] == "openai_compat"
    assert out["model"] == "mock-embed"
    assert out["toEmbed"] == out["total"] > 10
    assert (out["reused"], out["toPrune"]) == (0, 0)
    assert out["estimatedChars"] > 0
    assert on.calls == []
    assert not semantic.semantic_path("mockid").exists()
    assert SECRET not in json.dumps(out)
    # Disabled configuration may still be previewed (nothing leaves the machine).
    os.environ["EXPNOTE_EMBEDDING_ENABLED"] = "0"
    assert build("--dry-run")["enabled"] is False and on.calls == []


def test_live_build_then_incremental_rebuilds(world, on):
    first = build()
    total = first["total"]
    assert first["built"] is True and first["embedded"] == total
    assert (first["reused"], first["pruned"]) == (0, 0)
    assert first["dimensions"] == DIMS and first["provider"] == "openai_compat"
    assert on.embedded() == total and SECRET not in json.dumps(first)
    assert Path(first["path"]).is_file()

    on.calls.clear()
    again = build()
    assert (again["embedded"], again["reused"], again["pruned"]) == (0, total, 0)
    assert on.calls == []

    # Edit one note: only its chunk is embedded.
    note = world.proj / "notes/Alpha Note.md"
    touch_later(note, note.read_text(encoding="utf-8") + "\nA fresh payoff idea.\n")
    plan = build("--dry-run")
    assert (plan["toEmbed"], plan["reused"], plan["toPrune"]) == (1, total - 1, 0)
    assert on.calls == []
    edited = build()
    assert (edited["embedded"], edited["reused"], edited["pruned"]) == (1, total - 1, 0)
    assert edited["total"] == total and on.embedded() == 1
    assert "fresh payoff idea" in on.calls[-1]["inputs"][0]

    # Delete one note: its chunk is pruned, nothing is embedded.
    on.calls.clear()
    (world.proj / "notes/One/Same Name.md").unlink()
    plan = build("--dry-run")
    assert (plan["toEmbed"], plan["reused"], plan["toPrune"]) == (0, total - 1, 1)
    gone = build()
    assert (gone["embedded"], gone["reused"], gone["pruned"]) == (0, total - 1, 1)
    assert gone["total"] == total - 1 and on.calls == []
    stats = data("index", "semantic", "stats")
    assert stats["chunks"] == total - 1 and stats["stale"] is False


def test_force_and_model_change_embed_everything(world, on, monkeypatch):
    total = build()["total"]
    on.calls.clear()
    forced = build("--force")
    assert (forced["embedded"], forced["reused"]) == (total, 0)
    assert on.embedded() == total
    on.calls.clear()
    plan = build("--dry-run", "--model", "mock-embed-2")
    assert plan["toEmbed"] == total and plan["reused"] == 0 and plan["rebuild"]
    assert on.calls == []
    swapped = build("--model", "mock-embed-2")
    assert swapped["embedded"] == total and swapped["model"] == "mock-embed-2"
    assert {c["model"] for c in on.calls} == {"mock-embed-2"}
    # The environment model is the old one: the index no longer matches it.
    stats = data("index", "semantic", "stats")
    assert stats["compatible"] is False
    assert stats["builtWith"]["model"] == "mock-embed-2"
    on.calls.clear()
    monkeypatch.setenv("EXPNOTE_EMBEDDING_MODEL", "mock-embed-2")
    assert build()["embedded"] == 0


def test_a_failed_build_writes_nothing_and_keeps_the_old_index(world, on):
    build()
    path = semantic.semantic_path("mockid")
    before = path.read_bytes()
    note = world.proj / "notes/Alpha Note.md"
    touch_later(note, note.read_text(encoding="utf-8") + "\nNew line one.\n")
    on.status = 500
    out = run("index", "semantic", "build")
    assert out["ok"] is False and out["error"]["code"] == "SEMANTIC_UNAVAILABLE"
    assert out["_exit"] == 6 and SECRET not in json.dumps(out)
    assert path.read_bytes() == before
    assert not path.with_name("semantic.sqlite.building").exists()


def test_build_is_refused_while_a_two_store_recovery_is_pending(world, on):
    state = store_path("mockid").parent
    marker = state / ".two_store_pending.json"
    marker.write_text('{"pending": true}', encoding="utf-8")
    before = tree_state(state)
    for args in (("build",), ("build", "--dry-run"), ("stats",)):
        out = run("index", "semantic", *args)
        assert out["ok"] is False and out["_exit"] == 5, args
        assert out["error"]["code"] == "STORE_RECOVERY_PENDING"
    for mode in ("semantic", "hybrid"):
        out = run("search", "reward", "--mode", mode)
        assert out["error"]["code"] == "STORE_RECOVERY_PENDING" and out["_exit"] == 5
    assert on.calls == [] and not semantic.semantic_path("mockid").exists()
    assert marker.read_text(encoding="utf-8") == '{"pending": true}'
    assert tree_state(state) == before


def test_a_legacy_workspace_is_read_only_for_semantic_build(world, on):
    folder = make_legacy("w2")
    before = tree_state(folder)
    out = build()
    assert out["built"] is True
    assert tree_state(folder) == before
    found = run("search", "reward", "--mode", "hybrid", "--scope", "runs")
    assert found["_exit"] == 0 and tree_state(folder) == before
    assert LEGACY_TABLE not in json.dumps(out)


# ---- stats and clear --------------------------------------------------------------


def test_stats_report_config_without_the_key(world, on):
    before = data("index", "semantic", "stats")
    assert before["built"] is False and before["chunks"] == 0
    assert before["enabled"] is True and before["hasApiKey"] is True
    assert before["provider"] == "openai_compat" and before["model"] == "mock-embed"
    assert before["baseUrl"] == on.base and before["stale"] is None
    built = build()
    stats = data("index", "semantic", "stats")
    assert stats["built"] is True and stats["chunks"] == built["total"]
    assert sum(stats["byNamespace"].values()) == built["total"]
    assert {"ruling", "run", "note"} <= set(stats["byNamespace"])
    assert stats["dimensions"] == DIMS and stats["builtAt"]
    assert stats["stale"] is False and stats["compatible"] is True
    note = world.proj / "notes/Alpha Note.md"
    touch_later(note, note.read_text(encoding="utf-8") + "\nMore text.\n")
    assert data("index", "semantic", "stats")["stale"] is True
    assert SECRET not in json.dumps(stats) and SECRET not in json.dumps(before)


def test_clear_removes_the_cache_and_is_idempotent(world, on):
    build()
    path = semantic.semantic_path("mockid")
    for suffix in ("-wal", "-shm"):
        Path(str(path) + suffix).write_bytes(b"")
    cleared = data("index", "semantic", "clear")
    assert cleared["cleared"] is True and not path.exists()
    assert not Path(str(path) + "-wal").exists()
    assert xsearch.xsearch_path("mockid").is_file()  # the lexical cache stays
    assert data("index", "semantic", "clear")["cleared"] is False
    assert data("index", "semantic", "stats")["built"] is False


def test_nothing_secret_is_written_anywhere(world, on):
    build()
    run("search", "reward", "--mode", "hybrid")
    data("index", "semantic", "stats")
    needle = SECRET.encode()
    for root in (config_home(), data_home()):
        for path in root.rglob("*"):
            if path.is_file():
                assert needle not in path.read_bytes(), path


# ---- search modes -----------------------------------------------------------------


def test_semantic_mode_finds_what_lexical_cannot(world, on):
    build()
    assert run("search", "payoff", "--mode", "lexical", "--scope", "all")["data"][
        "hits"
    ] == []
    on.calls.clear()
    out = run("search", "payoff", "--mode", "semantic")
    assert out["_exit"] == 0 and out["warnings"] == []
    assert out["data"]["mode"] == "semantic" and out["data"]["matchMode"] == "semantic"
    hits = out["data"]["hits"]
    assert {("ruling", world.rul), ("term", world.term)} <= {
        (h["ns"], h["ref"]) for h in hits[:6]
    }
    assert all(h["legs"] == ["semantic"] for h in hits)
    # Reciprocal rank fusion with k = 60, rank starting at 1.
    assert [h["score"] for h in hits] == [
        round(1 / (60 + n), 6) for n in range(1, len(hits) + 1)
    ]
    assert out["meta"]["legs"] == ["semantic"]
    assert out["meta"]["semantic"]["used"] is True and SECRET not in json.dumps(out)
    assert [c["inputs"] for c in on.calls] == [["payoff"]]  # only the query


def test_hit_schema_is_the_same_in_every_mode(world, on):
    build()
    shapes = {}
    for mode in ("lexical", "semantic", "hybrid"):
        out = run("search", "reward", "--mode", mode, "--scope", "all")
        assert out["_exit"] == 0 and out["data"]["hits"], mode
        assert set(out["data"]) == {"matchMode", "mode", "scope", "hits"}
        shapes[mode] = {tuple(sorted(h)) for h in out["data"]["hits"]}
        assert all(
            isinstance(h["score"], float) and h["legs"] for h in out["data"]["hits"]
        )
    # Every hit of every mode carries the same keys, vault and xsearch alike.
    assert len({shape for ks in shapes.values() for shape in ks}) == 1
    assert xsearch.MODES == ("auto", "lexical", "semantic", "hybrid")


def test_hybrid_fuses_with_rrf_k_60(world, on):
    build()
    args = ("reward", "--scope", "methodology", "--limit", "200")
    lexical = hit_refs(run("search", *args, "--mode", "lexical"))
    semantic_ = hit_refs(run("search", *args, "--mode", "semantic"))
    hybrid = run("search", *args, "--mode", "hybrid")
    assert hybrid["data"]["mode"] == "hybrid" and hybrid["_exit"] == 0
    assert hybrid["meta"]["legs"] == ["xsearch", "semantic"]
    both = 0
    for hit in hybrid["data"]["hits"]:
        ref = (hit["ns"], hit["ref"])
        want, legs = 0.0, []
        if ref in lexical:
            want += 1 / (60 + lexical.index(ref) + 1)
            legs.append("xsearch")
        if ref in semantic_:
            want += 1 / (60 + semantic_.index(ref) + 1)
            legs.append("semantic")
        assert hit["legs"] == legs and hit["score"] == round(want, 6), ref
        both += len(legs) == 2
    assert both >= 1  # at least one hit is ranked by both legs
    scores = [h["score"] for h in hybrid["data"]["hits"]]
    assert scores == sorted(scores, reverse=True)
    assert {r for r in lexical + semantic_} == set(hit_refs(hybrid))


def test_auto_uses_hybrid_when_built_and_lexical_otherwise(world, on):
    plain = run("search", "reward", "--mode", "auto", "--scope", "all")
    assert plain["data"]["mode"] == "lexical" and on.calls == []  # not built yet
    assert plain["warnings"] == []
    build()
    on.calls.clear()
    out = run("search", "payoff", "--mode", "auto", "--scope", "all")
    assert out["data"]["mode"] == "hybrid"
    assert any("semantic" in h["legs"] for h in out["data"]["hits"])
    assert out["meta"]["semantic"]["used"] is True and len(on.calls) == 1
    # No scope at all: the default mode is auto, and semantic search is on.
    default = run("search", "reward")
    assert default["data"]["mode"] == "hybrid"
    assert any("semantic" in h["legs"] for h in default["data"]["hits"])
    assert any(len(h["legs"]) == 2 for h in default["data"]["hits"])


def test_default_search_is_unchanged_while_semantic_is_off(world, server, monkeypatch):
    out = run("search", "Alpha")
    assert out["_exit"] == 0 and out["data"]["hits"]
    assert "legs" not in out["data"]["hits"][0] and "semantic" not in out["meta"]
    assert server.calls == [] and out["warnings"] == []
    unified = run("search", "reward", "--scope", "all")
    assert unified["data"]["mode"] == "lexical" and "semantic" not in unified["meta"]


def test_lexical_mode_never_touches_the_config_or_the_embedder(world, on):
    build()
    on.calls.clear()
    write_config("enabled = [corrupt\n")  # lexical search must not even read it
    out = run("search", "reward", "--mode", "lexical", "--scope", "all")
    assert out["_exit"] == 0 and out["data"]["hits"] and on.calls == []
    assert out["data"]["mode"] == "lexical" and "semantic" not in out["meta"]
    assert all(h["legs"] != ["semantic"] and "semantic" not in h["legs"]
               for h in out["data"]["hits"])  # fmt: skip


def test_corrupt_config_stops_explicit_modes_and_only_warns_in_auto(world, on):
    build()
    write_config("enabled = [corrupt\n")
    for mode in ("semantic", "hybrid"):
        out = run("search", "reward", "--mode", mode)
        assert out["ok"] is False and out["error"]["code"] == "CONFIG_INVALID"
        assert out["_exit"] == 6
    auto = run("search", "reward", "--mode", "auto", "--scope", "all")
    assert auto["_exit"] == 0 and auto["data"]["hits"]
    assert [w["code"] for w in auto["warnings"]] == ["CONFIG_INVALID"]
    plain = run("search", "Alpha")
    assert plain["_exit"] == 0 and [w["code"] for w in plain["warnings"]] == [
        "CONFIG_INVALID"
    ]


# ---- fallbacks --------------------------------------------------------------------


@pytest.mark.parametrize("failure", ["http500", "timeout"])
def test_provider_failure_falls_back_to_lexical_with_a_warning(world, on, failure):
    build()
    lexical = hit_refs(run("search", "reward", "--mode", "lexical", "--scope", "all"))
    if failure == "http500":
        on.status = 500
    else:
        on.delay = 2.5
        write_config("timeout_seconds = 1\n")
    for mode in ("hybrid", "auto"):
        out = run("search", "reward", "--mode", mode, "--scope", "all")
        assert out["_exit"] == 0 and out["ok"] is True, mode
        assert [w["code"] for w in out["warnings"]] == ["SEMANTIC_UNAVAILABLE"]
        assert hit_refs(out) == lexical and out["data"]["mode"] == "lexical"
        assert out["meta"]["semantic"] == {"used": False}
        assert SECRET not in json.dumps(out)
    hard = run("search", "reward", "--mode", "semantic", "--scope", "all")
    assert hard["ok"] is False and hard["_exit"] == 6
    assert hard["error"]["code"] == "SEMANTIC_UNAVAILABLE"
    assert SECRET not in json.dumps(hard)


def test_missing_index_and_disabled_semantic(world, on, monkeypatch):
    lexical = hit_refs(run("search", "reward", "--mode", "lexical", "--scope", "all"))
    # Enabled but not built.
    quiet = run("search", "reward", "--mode", "auto", "--scope", "all")
    assert quiet["warnings"] == [] and hit_refs(quiet) == lexical
    warned = run("search", "reward", "--mode", "hybrid", "--scope", "all")
    assert [w["code"] for w in warned["warnings"]] == ["SEMANTIC_UNAVAILABLE"]
    assert "index semantic build" in warned["warnings"][0]["message"]
    assert hit_refs(warned) == lexical and warned["_exit"] == 0
    hard = run("search", "reward", "--mode", "semantic")
    assert hard["error"]["code"] == "SEMANTIC_UNAVAILABLE" and hard["_exit"] == 6
    assert hard["error"]["remediation"] == "expnote index semantic build"
    # Built, then switched off.
    build()
    on.calls.clear()
    monkeypatch.setenv("EXPNOTE_EMBEDDING_ENABLED", "0")
    assert run("search", "reward", "--mode", "auto", "--scope", "all")["warnings"] == []
    off = run("search", "reward", "--mode", "hybrid", "--scope", "all")
    assert [w["code"] for w in off["warnings"]] == ["SEMANTIC_UNAVAILABLE"]
    assert run("search", "reward", "--mode", "semantic")["_exit"] == 6
    assert on.calls == []


def test_an_index_from_another_model_is_not_used(world, on, monkeypatch):
    build()
    on.calls.clear()
    monkeypatch.setenv("EXPNOTE_EMBEDDING_MODEL", "mock-embed-2")
    quiet = run("search", "reward", "--mode", "auto", "--scope", "all")
    assert quiet["warnings"] == [] and quiet["data"]["mode"] == "lexical"
    warned = run("search", "reward", "--mode", "hybrid", "--scope", "all")
    assert "mock-embed-2" in warned["warnings"][0]["message"]
    assert run("search", "reward", "--mode", "semantic")["_exit"] == 6
    assert on.calls == []


def test_a_bad_mode_is_a_usage_error(world):
    out = run("search", "reward", "--mode", "fuzzy")
    assert out["error"]["code"] == "USAGE_BAD_OPTION" and out["_exit"] == 2


def test_images_and_whole_vault_stay_lexical(world, on):
    build()
    on.calls.clear()
    hard = run("search", "reward", "--mode", "semantic", "--images")
    assert hard["error"]["code"] == "USAGE_BAD_OPTION" and hard["_exit"] == 2
    soft = run("search", "reward", "--mode", "hybrid", "--images")
    assert soft["_exit"] == 0
    assert "SEMANTIC_UNAVAILABLE" in {w["code"] for w in soft["warnings"]}
    assert on.calls == []


# ---- filters ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_filters_apply_to_semantic_hits(world, on, mode):
    build()

    def hits(*args):
        out = run("search", "reward", "--mode", mode, "--limit", "200", *args)
        assert out["_exit"] == 0, out
        return out["data"]["hits"]

    everything = hits()
    assert {"ruling", "run", "note"} <= {h["ns"] for h in everything}
    assert {h["ns"] for h in hits("--scope", "methodology")} <= set(
        xsearch.METHODOLOGY_NS
    )
    assert "run" not in {h["ns"] for h in hits("--scope", "methodology")}
    runs = hits("--scope", "runs")
    assert runs and {h["ns"] for h in runs} <= set(xsearch.WORKSPACE_NS)
    assert {h["ns"] for h in hits("--ns", "ruling")} == {"ruling"}
    assert {h["ns"] for h in hits("--ns", "ruling", "--ns", "term")} <= {
        "ruling", "term",
    }  # fmt: skip
    w1 = hits("--workspace", "w1")
    assert w1 and {h["path"] for h in w1} == {"w1"}
    assert {h["ns"] for h in w1} <= {"run", "wsdoc", "benchmark", "collection"}
    assert hits("--workspace", "w2") != w1
    kinds = hits("--ns", "ruling", "--kind", "subject")
    assert {h["ref"] for h in kinds} == {world.rul}
    assert hits("--ns", "ruling", "--kind", "nothing-like-this") == []
    assert [h["ref"] for h in hits("--ns", "ruling", "--status", "in-force")] == [
        world.rul
    ]
    assert hits("--ns", "ruling", "--status", "retired") == []
    research = hits("--scope", "research")
    assert {h["ns"] for h in research} <= {
        "plan", "result", "evidence", "note", "legacy-decision", "todo",
    }  # fmt: skip
    notes = hits("--ns", "note", "--status", "closed")
    assert all(h["ns"] == "note" and h["status"] == "closed" for h in notes)


def test_vault_filters_apply_to_semantic_hits(world, on):
    build()
    out = run("search", "plateau", "--mode", "semantic", "--type", "theory")
    assert out["_exit"] == 0
    assert [(h["ns"], h["ref"]) for h in out["data"]["hits"]] == [
        ("note", "Alpha Note")
    ]
    hit = out["data"]["hits"][0]
    assert hit["path"].endswith("notes/Alpha Note.md") and hit["kind"] == "theory"
    assert hit["snippet"].startswith(f"{hit['path']}:{hit['line']}:")
    none = run("search", "plateau", "--mode", "semantic", "--type", "plan")
    assert all(h["ns"] == "plan" for h in none["data"]["hits"])
    by_plan = run("search", "plateau", "--mode", "hybrid", "--plan", "PLAN-900A")
    assert by_plan["_exit"] == 0
    assert by_plan["data"]["hits"] and all(
        h["ns"] in ("plan", "result", "evidence", "note")
        for h in by_plan["data"]["hits"]
    )


def test_stale_chunks_of_deleted_sources_are_dropped_at_query_time(world, on):
    build()
    (world.proj / "notes/Alpha Note.md").unlink()
    out = run("search", "plateau", "--mode", "semantic", "--ns", "note")
    assert out["_exit"] == 0
    assert "Alpha Note" not in {h["ref"] for h in out["data"]["hits"]}


def test_limit_and_cursor_page_semantic_hits(world, on):
    build()
    first = run("search", "reward", "--mode", "semantic", "--limit", "3")
    assert len(first["data"]["hits"]) == 3
    cursor = first["meta"]["nextCursor"]
    assert cursor
    second = run(
        "search", "reward", "--mode", "semantic", "--limit", "3", "--cursor", cursor
    )
    assert not {(h["ns"], h["ref"]) for h in second["data"]["hits"]} & set(
        hit_refs(first)
    )


def test_ranking_is_deterministic_with_ties(world, on):
    build()
    runs = [
        hit_refs(run("search", "zzzunseenword", "--mode", "semantic"))
        for _ in range(2)
    ]
    assert runs[0] == runs[1] and runs[0]


# ---- numerics ---------------------------------------------------------------------


def test_pure_python_scoring_matches_the_numpy_path(monkeypatch):
    blobs = [semantic._pack([1.0, 0.0, 0.0]), semantic._pack([0.6, 0.8, 0.0])]
    query = semantic._pack([0.6, 0.8, 0.0])
    monkeypatch.setattr(semantic, "_numpy", lambda: None)
    pure = semantic.score_blobs(query, blobs, 3)
    assert pure[0] == pytest.approx(0.6, abs=1e-6) and pure[1] == pytest.approx(1.0)
    numpy = pytest.importorskip("numpy")
    monkeypatch.setattr(semantic, "_numpy", lambda: numpy)
    assert semantic.score_blobs(query, blobs, 3) == pytest.approx(pure, abs=1e-6)


def test_vectors_round_trip_as_little_endian_float32():
    blob = semantic._pack([1.0, -2.5])
    assert blob == b"\x00\x00\x80\x3f\x00\x00\x20\xc0"
    assert list(semantic._unpack(blob)) == [1.0, -2.5]


# ---- local backend ----------------------------------------------------------------


def fake_fastembed(monkeypatch) -> list:
    created: list[str] = []

    class TextEmbedding:
        def __init__(self, model_name):
            created.append(model_name)

        def embed(self, texts):
            for text in texts:
                yield tuple(vector_of(text))  # like the numpy rows of the real one

    module = types.ModuleType("fastembed")
    module.TextEmbedding = TextEmbedding
    monkeypatch.setitem(sys.modules, "fastembed", module)
    return created


def test_local_provider_without_a_backend_is_a_structured_error(
    world, monkeypatch, server
):
    monkeypatch.setenv("EXPNOTE_EMBEDDING_ENABLED", "1")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "local")
    monkeypatch.setitem(sys.modules, "fastembed", None)  # import raises ImportError
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    out = run("index", "semantic", "build")
    assert out["ok"] is False and out["_exit"] == 6
    assert out["error"]["code"] == "SEMANTIC_UNAVAILABLE"
    assert out["error"]["remediation"] == "pip install 'expnote[semantic-local]'"
    assert not semantic.semantic_path("mockid").exists() and server.calls == []
    # A dry run never imports the backend.
    assert run("index", "semantic", "build", "--dry-run")["_exit"] == 0
    # Core search does not need it either.
    assert run("search", "reward", "--mode", "lexical", "--scope", "all")["_exit"] == 0
    # Explicit semantic mode needs an index first; hybrid warns and falls back.
    assert run("search", "reward", "--mode", "semantic")["_exit"] == 6
    hybrid = run("search", "reward", "--mode", "hybrid", "--scope", "all")
    assert hybrid["_exit"] == 0
    assert hybrid["warnings"][0]["code"] == "SEMANTIC_UNAVAILABLE"


@pytest.mark.parametrize("name", ["local", "fastembed"])
def test_local_provider_with_a_backend_builds_and_searches(world, monkeypatch, name):
    created = fake_fastembed(monkeypatch)
    monkeypatch.setenv("EXPNOTE_EMBEDDING_ENABLED", "1")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", name)
    out = build()
    assert out["provider"] == name and out["model"] == semantic.LOCAL_MODEL
    assert out["dimensions"] == DIMS and out["embedded"] == out["total"]
    assert created and created[0] == semantic.LOCAL_MODEL
    found = run("search", "payoff", "--mode", "semantic")
    assert found["_exit"] == 0 and found["data"]["hits"]
    assert ("ruling", world.rul) in hit_refs(found)
    stats = data("index", "semantic", "stats")
    assert stats["baseUrl"] is None and stats["hasApiKey"] is False


def test_sentence_transformers_is_used_when_it_is_the_only_backend(world, monkeypatch):
    monkeypatch.setitem(sys.modules, "fastembed", None)

    class SentenceTransformer:
        def __init__(self, name):
            self.name = name

        def encode(self, texts, normalize_embeddings=False):
            return [vector_of(t) for t in texts]

    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = SentenceTransformer
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    monkeypatch.setenv("EXPNOTE_EMBEDDING_ENABLED", "1")
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "local")
    assert build()["dimensions"] == DIMS
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "sentence-transformers")
    assert build()["embedded"] > 0  # another provider name: built afresh
    assert data("index", "semantic", "stats")["builtWith"]["provider"] == (
        "sentence-transformers"
    )


def test_unknown_provider_flag_is_a_usage_error(world, on):
    out = run("index", "semantic", "build", "--provider", "carrier-pigeon")
    assert out["error"]["code"] == "USAGE_BAD_OPTION" and out["_exit"] == 2


def test_human_output_of_the_index_commands(world, on):
    result = invoke("index", "semantic", "build", "--dry-run")
    assert result.exit_code == 0 and result.stdout.startswith("dry-run:")
    result = invoke("index", "semantic", "build")
    assert result.exit_code == 0 and result.stdout.startswith("built ")
    assert SECRET not in result.output
    assert payload(invoke("index", "semantic", "stats", "--json"))["ok"] is True

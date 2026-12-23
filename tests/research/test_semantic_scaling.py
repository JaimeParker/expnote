# ruff: noqa: F811  (the imported fixtures are used as parameters)
"""Semantic search at scale: exact cache, optional ANN file, SiliconFlow preset,
query instructions and cache, key file, windowed chunks and the eval harness.

All embeddings come from the mock endpoint of `test_semantic_search`; the ANN
tests skip when the optional `usearch` extra is not installed.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from readkit import data, invoke, run, touch_later
from test_semantic_search import (  # noqa: F401
    DIMS,
    SECRET,
    _clean_embedding_env,
    build,
    hit_refs,
    on,
    server,
    vector_of,
    write_config,
)
from test_xsearch_brief_read_links import world  # noqa: F401

from expnote.research import semantic, semantic_eval, vecindex
from expnote.research.errors import ResearchError
from expnote.workspace import config_home

KEY = "sk-file-secret-9876543210"


@pytest.fixture(autouse=True)
def _fresh_caches(monkeypatch):
    vecindex.drop_cache()
    vecindex._ANN.clear()
    semantic._QUERY_MEM.clear()
    slept: list[float] = []
    monkeypatch.setattr(semantic, "_sleep", slept.append)
    return slept


@pytest.fixture
def slept(_fresh_caches):
    return _fresh_caches


def key_file(text: str = KEY, mode: int = 0o600) -> Path:
    path = config_home() / "semantic.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


# ---- SiliconFlow preset -----------------------------------------------------------


def test_siliconflow_preset_defaults(monkeypatch):
    monkeypatch.setenv("EXPNOTE_EMBEDDING_PROVIDER", "siliconflow")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "env-key")
    cfg = semantic.resolve_config()
    assert cfg.provider == "siliconflow"
    assert cfg.model == "Qwen/Qwen3-Embedding-8B"
    assert cfg.base_url == "https://api.siliconflow.cn/v1"
    assert cfg.api_key == "env-key" and cfg.api_key_env == "SILICONFLOW_API_KEY"
    assert cfg.batch_size == 16 and cfg.timeout_seconds == 60
    assert cfg.dimensions is None  # the native 4096 unless the user truncates
    assert cfg.chunk_chars == 1200 and cfg.chunk_overlap == 150
    assert cfg.query_task and cfg.query_task.isascii()
    assert "siliconflow" in semantic.PROVIDERS


def test_siliconflow_sends_dimensions_and_the_instruction_only_on_queries(
    world, on, monkeypatch
):
    for name in ("PROVIDER", "MODEL", "BASE_URL", "API_KEY"):
        monkeypatch.delenv(f"EXPNOTE_EMBEDDING_{name}")
    write_config(
        'enabled = true\nprovider = "siliconflow"\n'
        f'base_url = "{on.base}"\ndimensions = {DIMS}\n'
    )
    key_file()
    out = build()
    assert out["provider"] == "siliconflow" and out["dimensions"] == DIMS
    assert {c["dimensions"] for c in on.calls} == {DIMS}
    assert {c["model"] for c in on.calls} == {"Qwen/Qwen3-Embedding-8B"}
    assert all(c["auth"] == f"Bearer {KEY}" for c in on.calls)
    assert not any("Instruct:" in t for c in on.calls for t in c["inputs"])
    assert max(len(c["inputs"]) for c in on.calls) <= 16
    on.calls.clear()
    out = run("search", "payoff", "--mode", "semantic")
    assert out["_exit"] == 0 and out["data"]["hits"]
    [call] = on.calls
    assert call["inputs"] == [f"Instruct: {semantic.DEFAULT_TASK}\nQuery: payoff"]
    assert KEY not in json.dumps(out)


def test_dimensions_are_truncated_and_renormalised_when_ignored(on):
    write_config("dimensions = 8\n")
    on.pad = 4  # the endpoint answers DIMS + 4 numbers whatever was asked
    cfg = semantic.resolve_config()
    [blob] = semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["payoff"])
    vec = semantic._unpack(blob)
    assert len(vec) == 8 and sum(x * x for x in vec) == pytest.approx(1.0, abs=1e-5)
    # Without a configured width the mismatch is still an error.
    write_config("")
    cfg = semantic.resolve_config()
    with pytest.raises(ResearchError):
        semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a", "b"], 8)


# ---- query instructions -----------------------------------------------------------


def test_query_instruction_resolution(monkeypatch):
    plain = semantic.resolve_config()
    assert plain.query_task is None and semantic.format_query(plain, "q") == "q"
    qwen = semantic.resolve_config(model="Qwen/Qwen3-Embedding-0.6B")
    assert qwen.query_task == semantic.DEFAULT_TASK  # chosen by the model name
    assert (
        semantic.format_query(qwen, "q")
        == f"Instruct: {semantic.DEFAULT_TASK}\nQuery: q"
    )
    write_config('query_instruction = "Find the rule that applies"\n')
    own = semantic.resolve_config(model="whatever")
    assert (
        semantic.format_query(own, "q")
        == "Instruct: Find the rule that applies\nQuery: q"
    )
    write_config('query_instruction = ""\n')
    off = semantic.resolve_config(provider="siliconflow")
    assert off.query_task is None and semantic.format_query(off, "q") == "q"
    write_config("query_instruction = 3\n")
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert caught.value.code == "CONFIG_INVALID"


def test_query_instruction_is_in_the_public_view(on):
    write_config('query_instruction = "Find the rule"\n')
    public = semantic.resolve_config().public()
    assert public["queryInstruction"] == "Find the rule"


# ---- query cache ------------------------------------------------------------------


def test_a_repeated_query_does_not_call_the_api_again(world, on):
    build()
    on.calls.clear()
    first = run("search", "payoff", "--mode", "semantic")
    assert len(on.calls) == 1
    again = run("search", "payoff", "--mode", "semantic")
    assert len(on.calls) == 1 and hit_refs(again) == hit_refs(first)
    # ... also from a fresh process (the persistent cache), but not for another query.
    semantic._QUERY_MEM.clear()
    run("search", "payoff", "--mode", "hybrid")
    assert len(on.calls) == 1
    run("search", "bonus", "--mode", "semantic")
    assert len(on.calls) == 2


def test_the_query_cache_holds_hashes_not_text_and_is_cleared(world, on):
    build()
    run("search", "payoff", "--mode", "semantic")
    path = semantic.query_cache_path("mockid")
    assert path.is_file() and path.parent == semantic.semantic_path("mockid").parent
    assert b"payoff" not in path.read_bytes()
    assert SECRET.encode() not in path.read_bytes()
    data("index", "semantic", "clear")
    assert not path.exists()


def test_a_changed_instruction_or_model_is_a_cache_miss(world, on):
    build()
    on.calls.clear()
    run("search", "payoff", "--mode", "semantic")
    write_config('query_instruction = "Find the rule that applies"\n')
    run("search", "payoff", "--mode", "semantic")
    assert [c["inputs"] for c in on.calls] == [
        ["payoff"], ["Instruct: Find the rule that applies\nQuery: payoff"],
    ]  # fmt: skip


def test_a_failed_query_is_not_cached(world, on):
    build()
    on.calls.clear()
    on.status = 500
    out = run("search", "payoff", "--mode", "semantic")
    assert out["_exit"] == 6
    on.status = 200
    assert run("search", "payoff", "--mode", "semantic")["_exit"] == 0
    assert len(on.calls) == 2


def test_the_query_cache_is_bounded(on):
    path = semantic.query_cache_path("mockid")
    path.parent.mkdir(parents=True, exist_ok=True)
    for n in range(semantic.QUERY_CACHE_MAX + 25):
        semantic._cache_put(path, f"k{n:04d}", b"\x00" * 4)
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM q").fetchone()[0] == (
            semantic.QUERY_CACHE_MAX
        )
        assert conn.execute("SELECT 1 FROM q WHERE key = 'k0000'").fetchone() is None
    finally:
        conn.close()


# ---- rate limits ------------------------------------------------------------------


def test_429_is_retried_with_backoff_then_succeeds(on, slept):
    on.script = [429, 429]
    cfg = semantic.resolve_config()
    [_] = semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert len(on.calls) == 3 and len(slept) == 2 and slept[0] < slept[1]


def test_retry_after_is_honoured_and_capped(on, slept):
    on.script, on.retry_after = [429], 7
    cfg = semantic.resolve_config()
    semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert slept == [7]
    on.script, on.retry_after = [429], 100000
    semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert slept[-1] == semantic.RETRY_MAX_WAIT


def test_persistent_429_fails_retryably_and_401_is_not_retried(on, slept):
    cfg = semantic.resolve_config()
    on.status = 429
    with pytest.raises(ResearchError) as caught:
        semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert caught.value.retryable and "429" in caught.value.message
    assert len(on.calls) == semantic.RATE_LIMIT_RETRIES + 1
    on.calls.clear()
    slept.clear()
    on.status = 401
    with pytest.raises(ResearchError):
        semantic.embed_texts(semantic.make_embedder(cfg), cfg, ["a"])
    assert len(on.calls) == 1 and slept == []


# ---- the key file -----------------------------------------------------------------


def test_default_key_file_and_precedence(monkeypatch):
    path = key_file(KEY + "\n")
    cfg = semantic.resolve_config()
    assert cfg.api_key == KEY and cfg.api_key_source == "file"
    assert cfg.api_key_file == str(path) == str(config_home() / "semantic.key")
    public = cfg.public()
    assert public["hasApiKey"] is True and public["apiKeySource"] == "file"
    assert KEY not in json.dumps(public) and KEY not in repr(cfg)
    monkeypatch.setenv("OPENAI_API_KEY", "named-env-key")
    write_config('provider = "openai"\n')
    cfg = semantic.resolve_config()
    assert cfg.api_key == "named-env-key" and cfg.api_key_source == "env"
    monkeypatch.setenv("EXPNOTE_EMBEDDING_API_KEY", "generic-env-key")
    assert semantic.resolve_config().api_key == "generic-env-key"


def test_no_key_file_means_no_key():
    cfg = semantic.resolve_config()
    assert cfg.api_key == "" and cfg.api_key_source is None
    assert cfg.public()["hasApiKey"] is False


def test_configured_key_file_path(tmp_path):
    other = tmp_path / "secrets" / "k.txt"
    other.parent.mkdir()
    other.write_text(KEY, encoding="utf-8")
    other.chmod(0o400)
    write_config(f'api_key_file = "{other}"\n')
    cfg = semantic.resolve_config()
    assert cfg.api_key == KEY and cfg.api_key_file == str(other)
    write_config(f'api_key_file = "{tmp_path / "missing"}"\n')
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert (
        caught.value.code == "CONFIG_INVALID" and "api_key_file" in caught.value.message
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o666])
def test_a_key_file_readable_by_group_or_others_is_refused(mode, monkeypatch):
    path = key_file(mode=mode)
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    error = caught.value
    assert error.code == "CONFIG_INVALID" and error.exit_code == 6
    assert f"chmod 600 {path}" in (error.remediation or "")
    assert KEY not in error.message and KEY not in (error.remediation or "")
    # An environment key wins, and the file is not even looked at.
    monkeypatch.setenv("EXPNOTE_EMBEDDING_API_KEY", "env-key")
    assert semantic.resolve_config().api_key == "env-key"


@pytest.mark.parametrize("text", ["", "\n", "two\nlines\n", "a b\n", "k\x00ey"])
def test_a_malformed_key_file_is_refused_without_echoing_it(text):
    key_file(text)
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert caught.value.code == "CONFIG_INVALID"
    for part in ("two", "lines", "a b"):
        assert part not in caught.value.message


def test_key_file_directory_and_unknown_hint(tmp_path):
    (config_home() / "semantic.key").mkdir(parents=True)
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert caught.value.code == "CONFIG_INVALID"
    (config_home() / "semantic.key").rmdir()
    write_config('api_key = "sk-literal"\n')
    with pytest.raises(ResearchError) as caught:
        semantic.resolve_config()
    assert (
        "api_key_file" in caught.value.message
        and "sk-literal" not in caught.value.message
    )


def test_the_key_from_a_file_is_sent_but_never_shown_or_stored(world, on, monkeypatch):
    monkeypatch.delenv("EXPNOTE_EMBEDDING_API_KEY")
    key_file()
    out = build()
    assert all(c["auth"] == f"Bearer {KEY}" for c in on.calls)
    stats = data("index", "semantic", "stats")
    assert stats["hasApiKey"] is True and stats["apiKeySource"] == "file"
    text = json.dumps(out) + json.dumps(stats)
    result = invoke("index", "semantic", "stats")
    on.status = 401
    failed = run("search", "reward", "--mode", "semantic")
    assert KEY not in text + result.output + json.dumps(failed)
    for root in (config_home().parent, semantic.semantic_path("mockid").parent):
        for path in root.rglob("*"):
            if path.is_file() and path.name != "semantic.key":
                assert KEY.encode() not in path.read_bytes(), path


# ---- chunk windows ----------------------------------------------------------------


def test_short_text_is_one_window():
    assert semantic.split_windows("short text", 100, 20) == ["short text"]


def test_long_text_is_cut_into_overlapping_windows_on_boundaries():
    paras = [f"Paragraph {n}. " + "word " * 30 for n in range(12)]
    text = "\n\n".join(paras)
    windows = semantic.split_windows(text, 400, 80)
    assert len(windows) > 3 and all(len(w) <= 400 for w in windows)
    assert windows == semantic.split_windows(text, 400, 80)  # deterministic
    joined = "\n".join(windows)
    assert all(f"Paragraph {n}." in joined for n in range(12))  # nothing lost
    for before, after in zip(windows, windows[1:], strict=False):
        # the seam is repeated: the end of one window opens the next
        assert any(before.endswith(after[:n]) for n in range(8, 81)), (before, after)
    plain = semantic.split_windows(text, 400, 0)
    assert sum(map(len, plain)) < sum(map(len, windows))  # no overlap, less text


def test_unbroken_and_cjk_text_is_still_cut():
    cjk = "奖励函数的设计直接影响训练的稳定性。" * 60
    windows = semantic.split_windows(cjk, 200, 30)
    assert len(windows) > 5 and all(0 < len(w) <= 200 for w in windows)
    assert "".join(windows).count("训练") >= cjk.count("训练")
    blob = "x" * 1000
    assert [len(w) for w in semantic.split_windows(blob, 300, 0)] == [
        300,
        300,
        300,
        100,
    ]


def test_sentence_marks_are_cut_points():
    # Full-width full stop, exclamation, question and semicolon, then ASCII ones.
    text = "a\u3002b\uff01c\uff1fd\uff1be!f?g;h\ni. j"
    assert semantic._ATOM.split(text) == [
        "a\u3002",
        "b\uff01",
        "c\uff1f",
        "d\uff1b",
        "e!",
        "f?",
        "g;",
        "h\n",
        "i. ",
        "j",
    ]


def test_chunk_settings_are_validated():
    for text in ("chunk_chars = 10\n", "chunk_chars = 500\nchunk_overlap = 400\n"):
        write_config(text)
        with pytest.raises(ResearchError) as caught:
            semantic.resolve_config()
        assert caught.value.code == "CONFIG_INVALID"


LONG_NOTE = "# Long note\n\n## Reward design\n\n" + "\n\n".join(
    f"Reward shaping paragraph {n}: " + "the payoff signal is dense. " * 12
    for n in range(10)
)


def test_oversized_sections_become_windows_that_carry_the_title(world, on):
    write_config("chunk_chars = 600\nchunk_overlap = 100\n")
    (world.proj / "notes/Long Note.md").write_text(LONG_NOTE, encoding="utf-8")
    out = build()
    texts = [t for c in on.calls for t in c["inputs"] if "Reward shaping" in t]
    assert len(texts) >= 4
    assert all(t.startswith("Long Note") and len(t) <= 600 + 80 for t in texts)
    assert any("Reward design" in t.split("\n\n", 1)[0] for t in texts[1:])
    conn = sqlite3.connect(semantic.semantic_path("mockid"))
    try:
        sections = [
            r[0]
            for r in conn.execute(
                "SELECT section FROM embeddings WHERE title = 'Long Note' "
                "ORDER BY section"
            )
        ]
    finally:
        conn.close()
    assert len(sections) >= len(texts) and any("~" in s for s in sections)
    assert out["total"] >= len(texts)
    hits = run("search", "payoff dense", "--mode", "semantic", "--ns", "note")
    hit = next(h for h in hits["data"]["hits"] if h["title"] == "Long Note")
    assert hit["moreSections"] >= 1 and hit["lineStart"] >= 1 and hit["snippet"]
    # An unchanged corpus reuses every window.
    on.calls.clear()
    assert build()["embedded"] == 0 and on.calls == []


def test_default_windows_replace_silent_truncation(world, on):
    (world.proj / "notes/Long Note.md").write_text(
        "# Big\n\n" + ("alpha beta gamma. " * 400), encoding="utf-8"
    )
    build()
    texts = [t for c in on.calls for t in c["inputs"] if "alpha beta" in t]
    assert len(texts) >= 3 and all(len(t) <= 2200 for t in texts)


# ---- the exact path: one read per file version ---------------------------------------


def make_vectors(path: Path, rows: list[tuple[int, str, list[float]]]) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(semantic.DDL)
    for rowid, ns, vec in rows:
        conn.execute(
            "INSERT INTO embeddings(rowid, chunk_key, ns, ref, path, section, title, "
            "text_sha256, vector, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (rowid, f"k{rowid}", ns, f"r{rowid}", None, "", "t", "s",
             semantic._pack(vec), "now"),
        )  # fmt: skip
    conn.commit()
    conn.close()


UNIT = [
    (3, "note", [1.0, 0.0, 0.0]),
    (7, "run", [0.0, 1.0, 0.0]),
    (9, "note", [0.6, 0.8, 0.0]),
    (12, "run", [0.0, 0.0, 1.0]),
]


@pytest.mark.parametrize("backend", ["numpy", "python"])
def test_exact_top_ranks_and_filters_namespaces(tmp_path, monkeypatch, backend):
    if backend == "numpy":
        pytest.importorskip("numpy")
    else:
        monkeypatch.setattr(vecindex, "numpy_module", lambda: None)
    db = tmp_path / "v.sqlite"
    make_vectors(db, UNIT)
    conn = sqlite3.connect(db)
    store = vecindex.load_exact(conn, 3)
    conn.close()
    assert len(store) == 4 and store.backend == backend
    query = semantic._pack([0.6, 0.8, 0.0])
    ranked = sorted(store.top(query, {"note", "run"}, 10), reverse=True)
    assert [r for _, r in ranked] == [9, 7, 3, 12]
    assert ranked[0][0] == pytest.approx(1.0, abs=1e-6)
    only_runs = sorted(store.top(query, {"run"}, 10), reverse=True)
    assert [r for _, r in only_runs] == [7, 12]
    assert store.top(query, {"nothing"}, 10) == []
    cut = store.top(query, {"note", "run"}, 2)
    assert {r for _, r in cut} >= {9, 7}


def test_the_matrix_is_read_once_per_file_version(tmp_path, monkeypatch):
    db = tmp_path / "v.sqlite"
    make_vectors(db, UNIT)
    loads = []
    real = vecindex.load_exact
    monkeypatch.setattr(
        vecindex,
        "load_exact",
        lambda conn, dims, only=None: loads.append(1) or real(conn, dims, only),
    )
    opener = lambda p: sqlite3.connect(p)  # noqa: E731
    first = vecindex.cached_exact(db, 3, opener)
    assert vecindex.cached_exact(db, 3, opener) is first and len(loads) == 1
    # A rebuilt file (atomic replace: new inode and mtime) is read again.
    new = tmp_path / "v.new"
    make_vectors(new, UNIT[:2])
    os.replace(new, db)
    second = vecindex.cached_exact(db, 3, opener)
    assert second is not first and len(second) == 2 and len(loads) == 2


def test_searches_in_one_process_load_the_vectors_once(world, on, monkeypatch):
    build()
    loads = []
    real = vecindex.load_exact
    monkeypatch.setattr(
        vecindex,
        "load_exact",
        lambda conn, dims, only=None: loads.append(1) or real(conn, dims, only),
    )
    for word in ("payoff", "bonus", "incentive"):
        assert run("search", word, "--mode", "semantic")["_exit"] == 0
    assert len(loads) == 1


def test_semantic_ranking_is_stable_across_backends(world, on, monkeypatch):
    build()
    pytest.importorskip("numpy")
    fast = hit_refs(run("search", "payoff", "--mode", "semantic", "--limit", "200"))
    vecindex.drop_cache()
    semantic._QUERY_MEM.clear()
    monkeypatch.setattr(vecindex, "numpy_module", lambda: None)
    pure = hit_refs(run("search", "payoff", "--mode", "semantic", "--limit", "200"))
    assert fast == pure and fast


# ---- stats line -------------------------------------------------------------------


def test_stats_name_the_active_backend(world, on):
    before = data("index", "semantic", "stats")
    assert before["vectorBackend"]["active"] == vecindex.exact_backend()
    build()
    stats = data("index", "semantic", "stats")
    backend = stats["vectorBackend"]
    assert backend["active"] == vecindex.exact_backend() and backend["ann"] is None
    assert backend["annAvailable"] == (vecindex.ann_backend() is not None)
    assert backend["annMinChunks"] == vecindex.ANN_MIN_CHUNKS
    text = invoke("index", "semantic", "stats").stdout
    assert f"backend: {vecindex.exact_backend()}" in text
    assert json.loads(invoke("index", "semantic", "stats", "--json").stdout)["ok"]


def test_config_validates_the_ann_settings():
    write_config('ann = "sometimes"\n')
    with pytest.raises(ResearchError):
        semantic.resolve_config()
    write_config('ann = "off"\nann_min_chunks = 10\n')
    cfg = semantic.resolve_config()
    assert cfg.ann == "off" and cfg.ann_min_chunks == 10
    assert cfg.public()["ann"] == "off"


# ---- the ANN file -----------------------------------------------------------------

ann_only = pytest.mark.skipif(
    vecindex.usearch_module() is None or vecindex.numpy_module() is None,
    reason="the optional `semantic-ann` extra is not installed",
)


def ann_files() -> list[Path]:
    return vecindex.ann_files(semantic.semantic_path("mockid"))


def build_id() -> str:
    conn = sqlite3.connect(semantic.semantic_path("mockid"))
    try:
        return dict(conn.execute("SELECT key, value FROM meta"))["build_id"]
    finally:
        conn.close()


@ann_only
def test_build_writes_an_ann_file_above_the_threshold(world, on):
    write_config("ann_min_chunks = 5\n")
    out = build()
    assert out["ann"]["built"] == "full" and out["ann"]["backend"] == "usearch"
    [path] = ann_files()
    assert path.name == f"semantic.{build_id()}.ann"
    assert path.parent == semantic.semantic_path("mockid").parent
    stats = data("index", "semantic", "stats")["vectorBackend"]
    assert stats["active"] == "usearch" and stats["ann"]["chunks"] == out["total"]
    assert stats["ann"]["sizeBytes"] == path.stat().st_size
    assert "backend: usearch" in invoke("index", "semantic", "stats").stdout


@ann_only
def test_no_ann_file_below_the_threshold_or_when_off(world, on):
    out = build()  # the default threshold is far above this corpus
    assert out["ann"] == {"built": None, "reason": "below ann_min_chunks"}
    assert ann_files() == []
    write_config("ann_min_chunks = 5\nann = 'off'\n")
    build("--force")
    assert ann_files() == []
    assert data("index", "semantic", "stats")["vectorBackend"]["active"] != "usearch"


@ann_only
def test_ann_search_matches_exact_search(world, on):
    write_config("ann_min_chunks = 5\n")
    build()
    via_ann = {
        w: hit_refs(run("search", w, "--mode", "semantic", "--limit", "200"))
        for w in ("payoff", "plateau", "warmup")
    }
    semantic._QUERY_MEM.clear()
    write_config("ann_min_chunks = 5\nann = 'off'\n")
    for word, refs in via_ann.items():
        exact = hit_refs(run("search", word, "--mode", "semantic", "--limit", "200"))
        assert set(refs) == set(exact) and refs, word
        assert refs[:3] == exact[:3], word


@ann_only
def test_ann_respects_namespace_filters(world, on):
    write_config("ann_min_chunks = 5\n")
    build()
    out = run("search", "payoff", "--mode", "semantic", "--ns", "ruling")
    assert out["_exit"] == 0 and out["data"]["hits"]
    assert {h["ns"] for h in out["data"]["hits"]} == {"ruling"}
    rare = run("search", "payoff", "--mode", "semantic", "--ns", "term")
    assert {h["ns"] for h in rare["data"]["hits"]} == {"term"}


def test_a_namespace_too_rare_among_the_nearest_is_ranked_exactly(
    tmp_path, monkeypatch
):
    db = tmp_path / "v.sqlite"
    make_vectors(
        db,
        [(n, "note" if n <= 12 else "run", [1.0, 0.0, 0.0]) for n in range(1, 14)],
    )
    conn = sqlite3.connect(db)

    class Graph:  # the nearest 8 are all notes
        def __len__(self):
            return 13

        def search(self, query, count):
            return [(1.0, n) for n in range(1, min(count, 8) + 1)]

    monkeypatch.setattr(vecindex, "CANDIDATES", 8)
    both = semantic._ann_pairs(conn, Graph(), b"", {"note", "run"})
    assert both is not None and len(both) == 8
    assert semantic._ann_pairs(conn, Graph(), b"", {"note"}) is not None
    # One run among 8 candidates is not enough; none at all asks for the exact path.
    assert semantic._ann_pairs(conn, Graph(), b"", {"run"}) is None

    class Short(Graph):  # a walk that came back with fewer than asked
        def search(self, query, count):
            return [(1.0, 1), (0.9, 2)]

    assert semantic._ann_pairs(conn, Short(), b"", {"note"}) is None
    conn.close()


@ann_only
def test_incremental_build_updates_the_graph_and_replaces_the_file(world, on):
    write_config("ann_min_chunks = 5\n")
    build()
    old_id, [old] = build_id(), ann_files()
    note = world.proj / "notes/Alpha Note.md"
    touch_later(note, note.read_text(encoding="utf-8") + "\nA unique gratuity idea.\n")
    (world.proj / "notes/One/Same Name.md").unlink()
    out = build()
    assert out["embedded"] == 1 and out["pruned"] == 1
    assert out["ann"]["built"] == "incremental"
    assert build_id() != old_id and not old.exists()
    [new] = ann_files()
    assert new.name == f"semantic.{build_id()}.ann"
    stats = data("index", "semantic", "stats")
    assert stats["vectorBackend"]["ann"]["chunks"] == stats["chunks"]
    hits = run("search", "gratuity", "--mode", "semantic", "--ns", "note")
    assert any(h["title"] == "Alpha Note" for h in hits["data"]["hits"])
    gone = run(
        "search", "Same Name", "--mode", "semantic", "--ns", "note", "--limit", "200"
    )
    assert "One/Same Name.md" not in [h["path"] for h in gone["data"]["hits"]]


@ann_only
def test_a_missing_ann_file_falls_back_and_the_next_build_restores_it(world, on):
    write_config("ann_min_chunks = 5\n")
    build()
    [path] = ann_files()
    path.unlink()
    stats = data("index", "semantic", "stats")["vectorBackend"]
    assert stats["active"] == vecindex.exact_backend() and stats["ann"] is None
    assert run("search", "payoff", "--mode", "semantic")["data"]["hits"]
    on.calls.clear()
    out = build()  # nothing to embed, but the derived file is rebuilt
    assert out["embedded"] == 0 and out["ann"]["built"] == "full"
    assert [p.name for p in ann_files()] == [path.name] and on.calls == []


@ann_only
def test_a_foreign_or_corrupt_ann_file_is_never_used(world, on):
    write_config("ann_min_chunks = 5\n")
    build()
    [path] = ann_files()
    good = path.read_bytes()
    path.write_bytes(b"not an index")
    vecindex._ANN.clear()
    out = run("search", "payoff", "--mode", "semantic")
    assert out["_exit"] == 0 and out["data"]["hits"]
    assert data("index", "semantic", "stats")["vectorBackend"]["active"] != "usearch"
    # A graph of another build id is ignored the same way.
    path.write_bytes(good)
    stranger = path.with_name("semantic.deadbeef.ann")
    path.rename(stranger)
    vecindex._ANN.clear()
    assert data("index", "semantic", "stats")["vectorBackend"]["ann"] is None


@ann_only
def test_a_failed_graph_build_keeps_the_new_vectors_and_drops_the_old_graph(
    world, on, monkeypatch
):
    write_config("ann_min_chunks = 5\n")
    build()
    before = (build_id(), [p.name for p in ann_files()])
    note = world.proj / "notes/Alpha Note.md"
    touch_later(note, note.read_text(encoding="utf-8") + "\nMore.\n")

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(vecindex, "build_ann", boom)
    out = run("index", "semantic", "build")
    # The graph is derived: the paid-for vectors are kept, the exact path answers.
    assert out["_exit"] == 0 and out["data"]["embedded"] == 1
    assert (
        out["data"]["ann"]["built"] is None
        and "RuntimeError" in out["data"]["ann"]["reason"]
    )
    assert [w["code"] for w in out["warnings"]] == ["ANN_BUILD_FAILED"]
    assert "disk full" not in json.dumps(out)
    assert build_id() != before[0] and ann_files() == []
    assert run("search", "payoff", "--mode", "semantic")["_exit"] == 0


@ann_only
def test_clear_removes_every_derived_file(world, on):
    write_config("ann_min_chunks = 5\n")
    build()
    run("search", "payoff", "--mode", "semantic")
    stray = semantic.semantic_path("mockid").with_name("semantic.x.ann.building")
    stray.write_bytes(b"")
    cleared = data("index", "semantic", "clear")
    assert cleared["cleared"] is True and ann_files() == [] and not stray.exists()
    assert not semantic.query_cache_path("mockid").exists()


def test_without_usearch_everything_runs_on_the_exact_path(world, on, monkeypatch):
    monkeypatch.setattr(vecindex, "usearch_module", lambda: None)
    write_config("ann_min_chunks = 5\n")
    out = build()
    assert out["ann"]["built"] is None and "usearch" in out["ann"]["reason"]
    assert ann_files() == []
    stats = data("index", "semantic", "stats")["vectorBackend"]
    assert (
        stats["annAvailable"] is False and stats["active"] == vecindex.exact_backend()
    )
    assert run("search", "payoff", "--mode", "semantic")["data"]["hits"]


@ann_only
def test_build_ann_full_and_incremental_round_trip(tmp_path):
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(3)
    mat = rng.standard_normal((200, 16)).astype("<f4")
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    rows = [(n + 1, "note", mat[n].tolist()) for n in range(200)]
    db = tmp_path / "semantic.sqlite"
    make_vectors(db, rows)
    conn = sqlite3.connect(db)
    first = tmp_path / "semantic.a.ann"
    assert vecindex.build_ann(first, conn, 16) == "full"
    # drop rows 1..5, add 201..203
    conn.execute("DELETE FROM embeddings WHERE rowid <= 5")
    extra = rng.standard_normal((3, 16)).astype("<f4")
    extra /= np.linalg.norm(extra, axis=1, keepdims=True)
    for n in range(3):
        conn.execute(
            "INSERT INTO embeddings(rowid, chunk_key, ns, ref, path, section, title, "
            "text_sha256, vector, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (201 + n, f"x{n}", "note", "r", None, "", "t", "s",
             semantic._pack(extra[n].tolist()), "now"),
        )  # fmt: skip
    conn.commit()
    second = tmp_path / "semantic.b.ann"
    mode = vecindex.build_ann(
        second, conn, 16, old=first, removed=[1, 2, 3, 4, 5], added=[201, 202, 203]
    )
    conn.close()
    assert mode == "incremental"
    ann = vecindex.AnnIndex(second, 16)
    assert len(ann) == 198
    top = ann.search(semantic._pack(extra[1].tolist()), 3)
    assert top[0][1] == 202 and top[0][0] == pytest.approx(1.0, abs=2e-3)
    assert not {1, 2, 3, 4, 5} & {
        r for _, r in ann.search(semantic._pack(mat[0].tolist()), 50)
    }
    # A big change is a fresh graph.
    conn = sqlite3.connect(db)
    again = vecindex.build_ann(
        tmp_path / "semantic.c.ann", conn, 16, old=second,
        removed=list(range(6, 120)), added=[],
    )  # fmt: skip
    conn.close()
    assert again == "full"


# ---- the eval harness -------------------------------------------------------------


def queries_file(tmp_path, world) -> Path:
    path = tmp_path / "queries.jsonl"
    lines = [
        {"query": "payoff", "expected": [world.rul]},
        {"query": "reward", "expected": [world.rul, f"term:{world.term}"]},
        {"query": "zzzqqq nothing", "expected": ["does-not-exist"]},
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return path


def test_eval_reports_recall_and_mrr_per_mode(world, on, tmp_path):
    build()
    path = queries_file(tmp_path, world)
    out = data("index", "semantic", "eval", "--queries", str(path), "--k", "10")
    assert out["queries"] == 3 and out["k"] == 10
    assert set(out["modes"]) == {"lexical", "semantic", "hybrid"}
    lexical, semantic_, hybrid = (
        out["modes"][m] for m in ("lexical", "semantic", "hybrid")
    )
    for row in out["modes"].values():
        assert set(row) == {"hitAtK", "mrr", "recallAtK"}
        assert all(0.0 <= v <= 1.0 for v in row.values())
    # `payoff` is a synonym only the embeddings know: lexical never finds it.
    assert semantic_["recallAtK"] > lexical["recallAtK"]
    assert semantic_["mrr"] > 0 and hybrid["hitAtK"] >= lexical["hitAtK"]
    assert "perQuery" not in out and SECRET not in json.dumps(out)


def test_eval_is_deterministic_and_details_list_ranks(world, on, tmp_path):
    build()
    path = queries_file(tmp_path, world)
    args = ("index", "semantic", "eval", "--queries", str(path), "--details")
    first = invoke(*args, "--json").stdout
    second = invoke(*args, "--json").stdout
    assert first == second
    body = json.loads(first)["data"]
    row = body["perQuery"][0]
    assert row["query"] == "payoff" and set(row["modes"]) == {
        "lexical",
        "semantic",
        "hybrid",
    }
    assert row["modes"]["lexical"]["ranks"] == {}
    assert row["modes"]["semantic"]["ranks"][world.rul] >= 1
    assert body["perQuery"][2]["modes"]["hybrid"]["recall"] == 0.0


def test_eval_modes_k_and_human_output(world, on, tmp_path):
    build()
    path = queries_file(tmp_path, world)
    out = data(
        "index", "semantic", "eval", "--queries", str(path), "--modes", "lexical"
    )
    assert list(out["modes"]) == ["lexical"]
    on.calls.clear()
    data("index", "semantic", "eval", "--queries", str(path), "--modes", "lexical")
    assert on.calls == []  # lexical never embeds
    text = invoke("index", "semantic", "eval", "--queries", str(path)).stdout
    assert "recall@10" in text and "semantic" in text and "mrr" in text.lower()
    one = data("index", "semantic", "eval", "--queries", str(path), "--k", "1")
    assert one["k"] == 1


def test_eval_instruction_override_changes_what_is_embedded(world, on, tmp_path):
    build()
    path = queries_file(tmp_path, world)
    on.calls.clear()
    data(
        "index", "semantic", "eval", "--queries", str(path), "--modes", "semantic",
        "--query-instruction", "Find the rule",
    )  # fmt: skip
    assert on.calls[0]["inputs"] == ["Instruct: Find the rule\nQuery: payoff"]
    on.calls.clear()
    semantic._QUERY_MEM.clear()
    data(
        "index", "semantic", "eval", "--queries", str(path), "--modes", "semantic",
        "--query-instruction", "",
    )  # fmt: skip
    assert on.calls[0]["inputs"] == ["payoff"]


def test_eval_refuses_a_bad_query_file(world, on, tmp_path):
    path = tmp_path / "bad.jsonl"
    for text in (
        "",
        "not json\n",
        '{"query": "x"}\n',
        '{"query": "", "expected": ["a"]}\n',
        '{"query": "x", "expected": []}\n',
        '{"query": "x", "expected": [1]}\n',
        "[1, 2]\n",
    ):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ResearchError) as info:
            semantic_eval.load_queries(path)
        assert info.value.code == "USAGE_BAD_OPTION", text
    # The command turns a loader refusal into its envelope and exit code.
    out = run("index", "semantic", "eval", "--queries", str(path))
    assert out["ok"] is False and out["error"]["code"] == "USAGE_BAD_OPTION"
    assert out["_exit"] == 2


def test_eval_needs_a_built_index_for_semantic_modes(world, on, tmp_path):
    path = queries_file(tmp_path, world)
    out = run("index", "semantic", "eval", "--queries", str(path))
    assert out["error"]["code"] == "SEMANTIC_UNAVAILABLE" and out["_exit"] == 6
    lexical = run(
        "index", "semantic", "eval", "--queries", str(path), "--modes", "lexical"
    )
    assert lexical["ok"] is True
    missing = run(
        "index", "semantic", "eval", "--queries", str(tmp_path / "nope.jsonl")
    )
    assert missing["error"]["code"] == "USAGE_BAD_OPTION"
    bad = run("index", "semantic", "eval", "--queries", str(path), "--modes", "fuzzy")
    assert bad["error"]["code"] == "USAGE_BAD_OPTION"

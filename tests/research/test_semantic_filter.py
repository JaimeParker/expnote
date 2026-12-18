# ruff: noqa: F811  (the imported fixtures are used as parameters)
"""Semantic chunk filters: numeric tables and dumps, composed run chunks, the
`chunk_filter` switch and the dry-run breakdown. Synthetic text only; every
embedding goes to the mock endpoint of `test_semantic_search`."""

from __future__ import annotations

import json

import pytest
from readkit import data, invoke, run, touch_later
from test_semantic_search import (  # noqa: F401
    _clean_embedding_env,
    build,
    hit_refs,
    on,
    server,
    write_config,
)
from test_xsearch_brief_read_links import workspace_sql, world  # noqa: F401

from expnote.research import ref_text, semantic
from expnote.research import semantic_filter as sf
from expnote.research.errors import ResearchError

TABLE = """Table 2 reports accuracy per method on the held-out tasks.

| Method | Acc | F1 |
|---|---|---|
| ResNet | 91.2 ± 0.3 | 90.1 |
| ViT | 93.0 | 92.4% |
| Ablation | - | |
| Notes | see text | n/a |

Accuracy rises with model size.
"""

DUMP = """Training log of the toy run:

epoch 1 loss 0.9123 acc 0.4410
epoch 2 loss 0.7011 acc 0.5521
epoch 3 loss 0.5522 acc 0.6613
epoch 4 loss 0.4120 acc 0.7002
epoch 5 loss 0.3011 acc 0.7554

The loss flattens after epoch four.
"""

PROSE = (
    "We ran 5 seeds for 100 epochs and reached 0.91 accuracy (see Figure 3);\n"
    "the 2nd ablation lost 3% on 12 of 20 tasks.\n"
)

META = {
    "algorithm": "ppo",
    "env": "ToyReach-v1",
    "seed": 3,
    "tags": ["baseline", "payoff"],
    "template": "toy-eval",
    "notes": "Sparse payoff needed twice as many steps before the first success.",
    "git_commit": "9f2c1ab7d3e4f5a6b7c8d9e0f1a2b3c4d5e6f708",
    "log_dir": "/data/mock/runs/run00001/logs",
    "cmd": "python train.py --algo ppo --seed 3",
    "wandb_url": "https://wandb.example/mock/run00001",
    "started_at": "2026-10-01T08:00:00+00:00",
    "container": "mock-train-7f3a9c",
    "host": "gpu-node-04",
    "checkpoint": "/data/mock/ckpt/step_1000.pt",
    "digest": "sha256:" + "ab" * 32,
    "launch": "CUDA_VISIBLE_DEVICES=0 torchrun --nproc 4 train.py",
    "blob": json.dumps({f"param_{i}": i * 7 for i in range(40)}),
}
MACHINE = (
    "9f2c1ab7", "/data/mock", "https://wandb", "python train.py", "2026-10-01T",
    "mock-train-7f3a9c", "gpu-node-04", "torchrun", "param_30", "sha256:",
)  # fmt: skip


def run_row(**fields) -> dict:
    row = {
        "id": "run00001", "topic": "Reward shaping", "status": "finished",
        "purpose": "Compare dense and sparse reward shaping on a toy task.",
        "relation": "", "result": "Dense shaping converged faster.",
        "analysis": "", "metadata_json": json.dumps(META),
    }  # fmt: skip
    return row | fields


def numeric_note(rows: int = 40) -> str:
    table = "\n".join(
        f"| step {i} | {i * 0.013:.4f} | {i * 7} | {i}% |" for i in range(rows)
    )
    return (
        "# Metrics appendix\n\n## Table A1\n\nRaw per-step training metrics of "
        "the toy run, logged at every step for the appendix.\n\n"
        f"| Step | Loss | Count | Pct |\n|---|---|---|---|\n{table}\n"
    )


# ---- numeric tables and dumps -----------------------------------------------------


def test_numeric_table_rows_go_but_header_and_prose_stay():
    out = sf.strip_numeric(TABLE)
    assert "Table 2 reports accuracy per method" in out
    assert "| Method | Acc | F1 |" in out and "|---|---|---|" in out
    assert "Accuracy rises with model size." in out
    assert "| Notes | see text | n/a |" in out  # mostly words: kept
    for gone in ("ResNet", "ViT", "Ablation", "91.2"):
        assert gone not in out
    assert "\n\n\n" not in out


def test_an_all_numeric_table_keeps_only_its_header():
    table = "\n".join(f"| step {i} | {i * 0.5} | {i * 7} | {i}% |" for i in range(9))
    out = sf.strip_numeric(
        f"Loss by step.\n\n| Step | Loss | Count | Pct |\n|---|---|---|---|\n{table}\n"
    )
    assert "Loss by step." in out and "| Step | Loss | Count | Pct |" in out
    assert "|---|" not in out and "step 7" not in out


def test_two_column_parameter_tables_are_kept():
    text = "| name | value |\n|---|---|\n| lr | 0.001 |\n| warmup | 500 |\n"
    assert sf.strip_numeric(text) == text


def test_prose_with_numbers_is_untouched():
    assert sf.strip_numeric(PROSE) == PROSE
    assert sf.strip_numeric("") == ""
    assert sf.strip_numeric("no table, no numbers\n") == "no table, no numbers\n"


def test_numeric_dumps_go_only_when_long_and_dominated_by_numbers():
    out = sf.strip_numeric(DUMP)
    assert "Training log of the toy run:" in out and "flattens" in out
    assert "0.9123" not in out and "epoch 3" not in out
    short = "epoch 1 loss 0.91 acc 0.44\nepoch 2 loss 0.70 acc 0.55\n"
    assert sf.strip_numeric(short) == short  # three lines or fewer: kept
    csv = "intro line\n" + "\n".join(f"{i},{i * 0.5},{i * 3}" for i in range(6))
    assert sf.strip_numeric(csv) == "intro line"


def test_meaningful_characters_ignore_digits_and_table_syntax():
    assert sf.meaningful_chars("| 1 | 2.5 | -- |\n|---|---|") == 0
    assert sf.meaningful_chars("## Results\n\nLoss 0.5") == len("ResultsLoss")


# ---- run records ------------------------------------------------------------------


def test_a_run_becomes_one_compact_chunk_without_machine_values():
    parts = sf.split_run(ref_text.run_text(run_row()))
    text = parts.compact
    for kept in (
        "status: finished", "Compare dense and sparse reward shaping",
        "Dense shaping converged faster", "algorithm: ppo", "env: ToyReach-v1",
        "seed: 3", "baseline", "template: toy-eval", "Sparse payoff needed",
    ):  # fmt: skip
        assert kept in text, kept
    for gone in MACHINE:
        assert gone not in text, gone
    assert not parts.long_fields and not parts.long_meta


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("output_dir", "runs/exp1/out"),
        ("config", "configs/base.yaml"),
        ("endpoint", "http://10.0.0.5:8080/v1"),
        ("sha", "9f2c1ab7d3e4f5a6"),
        ("when", "2026-10-01"),
        ("epoch_ms", "1767225600000"),
        ("shell", "bash run.sh --fast --seed 3"),
        ("addr", "10.1.2.3"),
        ("pod", "trainer-0"),
        ("job", "train-9f2c1ab7"),
        ("dump", "x" * 80),
        ("cfg", json.dumps({f"k{i}": i for i in range(40)})),
    ],
)
def test_machine_values_are_dropped_whatever_their_key(key, value):
    entry = ref_text.run_text(
        run_row(metadata_json=json.dumps({"algorithm": "ppo", key: value}))
    )
    assert f"{key}: " not in sf.split_run(entry).compact


def test_descriptive_values_survive():
    meta = {
        "method": "curriculum", "task": "stack the cube", "seed": 0,
        "tags": ["a", "b"], "ratio": 0.25, "ok": True, "lr": "3e-4",
        "summary": "A short human summary of the setup.",
    }  # fmt: skip
    text = sf.split_run(
        ref_text.run_text(run_row(metadata_json=json.dumps(meta)))
    ).compact
    for key in meta:
        assert f"{key}: " in text, key
    assert "stack the cube" in text


def test_long_human_fields_get_their_own_chunks():
    long_purpose = "We want to know whether warmup helps. " * 20
    note = "Observed behaviour of the policy over the whole run. " * 8
    meta = META | {"notes": note}
    text = ref_text.run_text(
        run_row(purpose=long_purpose, metadata_json=json.dumps(meta))
    )
    whole = sf.split_run(text)  # a short run: nothing is kept apart
    assert not whole.long_fields and not whole.long_meta
    assert "whether warmup helps" in whole.compact and note.strip() in whole.compact
    parts = sf.split_run(text, frozenset({"purpose", "metadata"}))
    assert parts.long_fields == frozenset({"purpose"})
    assert "whether warmup helps" not in parts.compact
    assert "algorithm: ppo" in parts.compact and "notes:" not in parts.compact
    assert note.strip() in parts.long_meta and "algorithm" not in parts.long_meta


def test_text_that_looks_like_a_field_heading_is_not_lost():
    purpose = "Keep it simple.\n\n## result\n\nnot a field of its own"
    parts = sf.split_run(ref_text.run_text(run_row(purpose=purpose)))
    assert "not a field of its own" in parts.compact
    assert "Dense shaping converged faster" in parts.compact


def test_a_run_without_metadata_or_text_still_has_a_status():
    row = run_row(purpose="", result="", metadata_json="{}")
    assert sf.split_run(ref_text.run_text(row)).compact == "status: finished"


# ---- configuration ----------------------------------------------------------------


def test_filter_settings_default_on_and_validate():
    cfg = semantic.resolve_config()
    assert cfg.chunk_filter is True and cfg.min_chunk_chars == 40
    assert cfg.public()["chunkFilter"] is True
    assert cfg.public()["minChunkChars"] == 40
    write_config("chunk_filter = false\nmin_chunk_chars = 10\n")
    cfg = semantic.resolve_config()
    assert (cfg.chunk_filter, cfg.min_chunk_chars) == (False, 10)
    for bad in ('chunk_filter = "maybe"\n', "min_chunk_chars = -1\n"):
        write_config(bad)
        with pytest.raises(ResearchError) as caught:
            semantic.resolve_config()
        assert caught.value.code == "CONFIG_INVALID"


# ---- the build --------------------------------------------------------------------


@pytest.fixture
def corpus(world):
    """`world` plus a numeric appendix note and machine-heavy run metadata."""
    (world.proj / "notes/Metrics Appendix.md").write_text(
        numeric_note() + "\n## Prose\n\nThe table above is a raw dump.\n",
        encoding="utf-8",
    )
    (world.proj / "notes/Only Numbers.md").write_text(
        "# Raw\n\n| a | b |\n|---|---|\n" + "| 1 | 2 |\n" * 10, encoding="utf-8"
    )
    (world.proj / "notes/Log Note.md").write_text(
        f"# Log note\n\nRun summary.\n\n{DUMP}", encoding="utf-8"
    )
    workspace_sql(
        "w1",
        (
            "UPDATE runs SET metadata_json = ? WHERE id = 'run00001'",
            (json.dumps(META),),
        ),
    )
    return world


def sent(server) -> list[str]:
    return [text for call in server.calls for text in call["inputs"] or []]


def test_dry_run_reports_a_deterministic_breakdown(corpus, on):
    first = build("--dry-run")
    assert first == build("--dry-run") and on.calls == []
    by_ns = first["byNamespace"]
    assert list(by_ns) == sorted(by_ns)
    assert sum(v["chunks"] for v in by_ns.values()) == first["total"]
    assert sum(v["toEmbed"] for v in by_ns.values()) == first["toEmbed"]
    assert sum(v["estimatedChars"] for v in by_ns.values()) == first["estimatedChars"]
    assert first["filtered"]["enabled"] is True
    assert first["filtered"]["chunks"] > 0 and first["filtered"]["chars"] > 0
    assert (
        sum(v["filteredChunks"] for v in by_ns.values()) == first["filtered"]["chunks"]
    )
    assert by_ns["run"]["filteredChunks"] >= 0 and by_ns["note"]["filteredChars"] > 0
    assert json.dumps(first, sort_keys=True) == json.dumps(
        build("--dry-run"), sort_keys=True
    )


def test_the_dry_run_text_lists_each_namespace(corpus, on):
    text = invoke("index", "semantic", "build", "--dry-run").stdout
    assert text.startswith("dry-run:") and "removed by filters" in text
    assert "\n  note:" in text and "\n  run:" in text


def test_filters_shrink_the_corpus_and_the_switch_turns_them_off(corpus, on):
    write_config("chunk_filter = false\n")
    plain = build("--dry-run")
    assert plain["filtered"] == {"enabled": False, "chunks": 0, "chars": 0}
    write_config("")
    kept = build("--dry-run")
    assert kept["total"] < plain["total"]
    assert kept["estimatedChars"] < plain["estimatedChars"]
    removed = kept["filtered"]
    assert removed["chunks"] == plain["total"] - kept["total"]
    assert removed["chars"] == plain["estimatedChars"] - kept["estimatedChars"]


def test_numeric_text_never_reaches_the_provider(corpus, on):
    build()
    texts = sent(on)
    joined = "\n".join(texts)
    for gone in ("0.0130", "step 17", "epoch 3 loss", "gpu-node-04", "param_30"):
        assert gone not in joined, gone
    assert any("| Step | Loss | Count | Pct |" in t for t in texts)
    assert any("The table above is a raw dump." in t for t in texts)
    assert any("The loss flattens after epoch four." in t for t in texts)
    # A note that is a numeric table only is not embedded at all.
    assert not any(t.startswith("Only Numbers") for t in texts)
    # A short plain note is not touched by the size threshold.
    assert any("First." in t for t in texts)


def test_switch_off_sends_everything_as_before(corpus, on):
    write_config("chunk_filter = false\n")
    build()
    joined = "\n".join(sent(on))
    for there in ("0.0130", "epoch 3 loss", "gpu-node-04"):
        assert there in joined, there


def test_each_run_is_one_compact_chunk_unless_it_has_long_fields(corpus, on):
    write_config("chunk_filter = false\n")
    plain = build("--dry-run")["byNamespace"]["run"]["chunks"]
    write_config("")
    build()
    texts = [t for t in sent(on) if t.startswith("run00001 ")]
    assert len(texts) == 1
    assert "algorithm: ppo" in texts[0] and "status: running" in texts[0]
    assert "template: toy-eval" in texts[0]
    assert build("--dry-run")["byNamespace"]["run"]["chunks"] <= plain


def test_a_composed_run_chunk_is_still_found_by_meaning(corpus, on):
    build()
    out = run("search", "payoff", "--mode", "semantic", "--scope", "runs")
    assert out["_exit"] == 0 and ("run", "w1:run00001") in hit_refs(out)


def test_unchanged_chunks_are_reused_and_toggling_re_embeds_only_the_changed(
    corpus, on
):
    first = build()
    on.calls.clear()
    again = build()
    assert (again["embedded"], again["reused"]) == (0, first["total"])
    assert on.calls == []
    # Changed text means a changed hash: only those chunks go out again.
    write_config("chunk_filter = false\n")
    plan = build("--dry-run")
    assert 0 < plan["toEmbed"] < plan["total"]
    assert plan["reused"] > 0
    # An edit to one note re-embeds that note's chunk and nothing else.
    write_config("")
    note = corpus.proj / "notes/Alpha Note.md"
    touch_later(note, note.read_text(encoding="utf-8") + "\nA fresh payoff idea.\n")
    edited = build("--dry-run")
    assert (edited["toEmbed"], edited["reused"]) == (1, edited["total"] - 1)


def test_the_threshold_is_configurable(corpus, on):
    write_config("min_chunk_chars = 0\n")
    low = build("--dry-run")["total"]
    write_config("min_chunk_chars = 400\n")
    high = build("--dry-run")["total"]
    assert high < low
    assert data("index", "semantic", "stats")["minChunkChars"] == 400


def test_a_long_run_keeps_its_long_human_fields_as_their_own_chunks(corpus, on):
    purpose = "We want to know whether warmup helps the policy. " * 12
    note = "Observed behaviour of the policy over the whole run. " * 9
    workspace_sql(
        "w1",
        (
            "UPDATE runs SET purpose = ?, metadata_json = ? WHERE id = 'run00001'",
            (purpose, json.dumps(META | {"notes": note})),
        ),
    )
    build()
    texts = [t for t in sent(on) if t.startswith("run00001 ")]
    assert len(texts) == 3
    compact = next(t for t in texts if "algorithm: ppo" in t)
    assert "whether warmup helps" not in compact and "notes:" not in compact
    assert any(t.count("whether warmup helps") >= 10 for t in texts)
    assert any(t.count("Observed behaviour") >= 9 for t in texts)
    assert not any(m in t for t in texts for m in MACHINE)
    # Each piece points at a real section of the run: the search resolves it.
    out = run("search", "warmup", "--mode", "semantic", "--scope", "runs")
    assert ("run", "w1:run00001") in hit_refs(out)

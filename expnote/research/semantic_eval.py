"""Retrieval quality of lexical, semantic and hybrid search on a query file.

`index semantic eval --queries FILE.jsonl` runs every query through
`xsearch.unified_search` in each mode and scores the ranked hits against the
refs the query should find. One JSON object per line:

    {"query": "payoff for the agent", "expected": ["RUL-0001", "note:Alpha Note"]}

An expected item matches a hit by its `ref`, by `ns:ref`, or by its vault path.
Per query: recall@k (share of the expected items found in the top k) and the
reciprocal rank of the first match; the report averages them per mode. Pure
functions of the file, the index and the (deterministic) search: the same input
gives the same bytes. Nothing is written.
"""

from __future__ import annotations

import json
from pathlib import Path

from expnote.research.errors import ResearchError

EVAL_MODES = ("lexical", "semantic", "hybrid")
MAX_QUERIES = 5000
MAX_BYTES = 8 * 1024 * 1024


def _bad(message: str) -> ResearchError:
    return ResearchError("USAGE_BAD_OPTION", message, exit_code=2)


def parse_modes(text: str | None) -> list[str]:
    if not text:
        return list(EVAL_MODES)
    modes = [m.strip() for m in text.split(",") if m.strip()]
    unknown = [m for m in modes if m not in EVAL_MODES]
    if unknown or not modes:
        raise _bad(f"--modes is a comma list of {', '.join(EVAL_MODES)}")
    return [m for m in EVAL_MODES if m in modes]


def load_queries(path: Path) -> list[dict]:
    """The `{query, expected}` lines of a JSONL file (blank lines skipped)."""
    try:
        if path.stat().st_size > MAX_BYTES:
            raise _bad(f"{path.name} is larger than {MAX_BYTES // 1024 // 1024} MiB")
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise _bad(f"--queries file {path} does not exist") from None
    except (OSError, UnicodeDecodeError) as error:
        raise _bad(f"cannot read {path.name}: {type(error).__name__}") from None
    out: list[dict] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            raise _bad(f"{path.name} line {number} is not JSON") from None
        query = item.get("query") if isinstance(item, dict) else None
        expected = item.get("expected") if isinstance(item, dict) else None
        if (
            not isinstance(query, str)
            or not query.strip()
            or not isinstance(expected, list)
            or not expected
            or not all(isinstance(e, str) and e for e in expected)
        ):
            raise _bad(
                f"{path.name} line {number} needs a non-empty string `query` and "
                "a non-empty list of strings `expected`"
            )
        out.append({"query": query.strip(), "expected": list(dict.fromkeys(expected))})
    if not out:
        raise _bad(f"{path.name} holds no queries")
    if len(out) > MAX_QUERIES:
        raise _bad(f"{path.name} holds more than {MAX_QUERIES} queries")
    return out


def _names(hit: dict) -> set[str]:
    names = {hit.get("ref") or "", f"{hit.get('ns')}:{hit.get('ref')}"}
    if hit.get("path"):
        names.add(hit["path"])
    return names


def score_query(hits: list[dict], expected: list[str], k: int) -> dict:
    """`{recall, rr, ranks}` of one ranked hit list (`ranks`: expected item to
    its first 1-based rank within the top `k`)."""
    ranks: dict[str, int] = {}
    for rank, hit in enumerate(hits[:k], 1):
        names = _names(hit)
        for item in expected:
            if item in names and item not in ranks:
                ranks[item] = rank
    first = min(ranks.values()) if ranks else 0
    return {
        "recall": round(len(ranks) / len(expected), 4),
        "rr": round(1 / first, 4) if first else 0.0,
        "ranks": dict(sorted(ranks.items(), key=lambda kv: (kv[1], kv[0]))),
    }


def evaluate(
    view, queries: list[dict], modes: list[str], k: int, *, details: bool = False
) -> dict:
    """The report; a semantic or hybrid mode that cannot use the index fails with
    `SEMANTIC_UNAVAILABLE` instead of quietly scoring the lexical fallback."""
    from expnote.research import semantic, xsearch
    from expnote.research.search import SearchFilters

    per_query = []
    for item in queries:
        row = {"query": item["query"], "expected": item["expected"], "modes": {}}
        for mode in modes:
            found = xsearch.unified_search(
                view, item["query"], SearchFilters(),
                xsearch.UnifiedOptions(scope="all", mode=mode),
            )  # fmt: skip
            if mode != "lexical" and not (found["_meta"].get("semantic") or {}).get(
                "used"
            ):
                warning = (found["_warnings"] or [{}])[0].get("message", "")
                raise semantic.unavailable(
                    f"--modes {mode} needs a usable semantic index"
                    + (f" ({warning})" if warning else ""),
                    remediation="expnote index semantic build",
                )
            row["modes"][mode] = score_query(found["hits"], item["expected"], k)
        per_query.append(row)
    summary = {}
    for mode in modes:
        scores = [r["modes"][mode] for r in per_query]
        n = len(scores)
        summary[mode] = {
            "recallAtK": round(sum(s["recall"] for s in scores) / n, 4),
            "mrr": round(sum(s["rr"] for s in scores) / n, 4),
            "hitAtK": round(sum(1 for s in scores if s["ranks"]) / n, 4),
        }
    report = {"queries": len(queries), "k": k, "modes": summary}
    if details:
        report["perQuery"] = per_query
    return report


def render(report: dict) -> str:
    lines = [f"{report['queries']} queries, k = {report['k']}"]
    for mode, row in report["modes"].items():
        lines.append(
            f"{mode:<9} recall@{report['k']} {row['recallAtK']:.4f}  "
            f"mrr {row['mrr']:.4f}  hit@{report['k']} {row['hitAtK']:.4f}"
        )
    return "\n".join(lines)

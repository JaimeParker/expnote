"""The run-templates contract (docs/design/run-templates.md) keeps itself honest.

It parses the `json template=<id>` examples, resolves `extends`/`use` with a small
reference implementation of the merge rules, and checks the structure the doc promises.
It also checks the lane table (exclusive ownership of files) and the Wilson reference
values. Nothing here touches product code: the doc is the artefact under test.
"""

from __future__ import annotations

import copy
import json
import re
from math import sqrt
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
DOC = ROOT / "docs/design/run-templates.md"
TEXT = DOC.read_text(encoding="utf-8")

KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
TEMPLATE_ID = re.compile(r"^[a-z][a-z0-9_-]{0,47}$")
SECTION_ID = re.compile(r"^[a-z][a-z0-9_-]*$")
BASE_FIELDS = {"purpose", "relation", "result", "analysis", "status", "id"}
TOP_KEYS = {
    "kind", "schema_version", "id", "version", "label", "description", "extends",
    "abstract", "preset", "namespace", "validation", "labels", "hide", "statuses",
    "fields", "list", "sections", "benchmark", "projection", "rig",
}  # fmt: skip
RESERVED_NULL = {"compare", "adapters", "field_types"}
SECTION_KEYS = {
    "id", "component", "v", "title", "region", "dom_id", "when", "editable",
    "edit", "options", "use",
}  # fmt: skip
FIELD_KEYS = {
    "key", "type", "label", "help", "unit", "values", "item", "columns",
    "required", "requires",
}  # fmt: skip
COLUMN_KEYS = {"id", "source", "label", "col", "render"}
PREDICATES = {"present", "absent", "equals", "any", "all"}


def _table_ids(heading: str, column: int = 0) -> set[str]:
    """Backticked ids in one column of the first table after `heading`."""
    start = TEXT.index(heading)
    ids: set[str] = set()
    started = False
    for line in TEXT[start:].splitlines()[1:]:
        if line.startswith("|"):
            started = True
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if column < len(cells):
                ids.update(re.findall(r"`([a-z][a-z0-9-]*)`", cells[column]))
        elif started:
            break
    return ids


FIELD_TYPES = _table_ids("## 4. Field types")
COMPONENTS = _table_ids("### 9.5 Built-in components")


def _blocks() -> dict[str, dict]:
    found = re.findall(r"```json template=([a-z0-9_-]+)\n(.*?)\n```", TEXT, re.S)
    return {name: json.loads(body) for name, body in found}


BLOCKS = _blocks()


def _merge(child: dict, blocks: dict[str, dict], depth: int = 0) -> dict:
    """Reference implementation of §3.2 (the contract, as code)."""
    assert depth <= 8, "extends too deep"
    parent_id = child.get("extends")
    if not parent_id:
        return copy.deepcopy(child)
    parent = _merge(blocks[parent_id], blocks, depth + 1)
    out = copy.deepcopy(parent)
    out.pop("abstract", None)
    for key, value in child.items():
        if key in {"fields", "sections", "labels", "hide", "rig"}:
            continue
        out[key] = copy.deepcopy(value)
    out["labels"] = {**parent.get("labels", {}), **child.get("labels", {})}
    out["hide"] = sorted(set(parent.get("hide", [])) | set(child.get("hide", [])))
    by_key = {f["key"]: f for f in parent.get("fields", [])}
    order = [f["key"] for f in parent.get("fields", [])]
    for field in child.get("fields", []):
        if field["key"] in by_key:
            by_key[field["key"]] = {**by_key[field["key"]], **field}
        else:
            by_key[field["key"]] = field
            order.append(field["key"])
    out["fields"] = [by_key[k] for k in order]
    if "sections" in child:
        library = {s["id"]: s for s in parent.get("sections", [])}
        sections = []
        for entry in child["sections"]:
            if "use" in entry:
                base = copy.deepcopy(library[entry["use"]])
                over = {k: v for k, v in entry.items() if k != "use"}
                options = {**base.get("options", {}), **over.pop("options", {})}
                base.update(over)
                base["options"] = options
                sections.append(base)
            else:
                sections.append(entry)
        out["sections"] = sections
    return out


def _predicate_keys(when: dict) -> list[str]:
    assert len(when) == 1 and set(when) <= PREDICATES, when
    ((name, arg),) = when.items()
    if name in {"present", "absent"}:
        return [arg]
    if name == "equals":
        return [arg[0]]
    return [k for p in arg for k in _predicate_keys(p)]


def _check_field(field: dict, where: str) -> None:
    assert set(field) <= FIELD_KEYS, (where, set(field) - FIELD_KEYS)
    assert KEY.match(field["key"]) or SECTION_ID.match(field["key"]), where
    assert field.get("type") in FIELD_TYPES, (where, field.get("type"))
    if field["type"] == "enum":
        assert field.get("values"), where
    if field["type"] in {"table", "kv"}:
        assert field.get("columns"), where
        for col in field["columns"]:
            assert col["type"] in FIELD_TYPES, (where, col)
            if col["type"] == "enum":
                assert col.get("values"), (where, col)
    if field["type"] == "list":
        assert field.get("item") in FIELD_TYPES, where


def test_doc_declares_the_contract_vocabulary():
    assert {
        "scalar",
        "qty",
        "ratio",
        "kv",
        "table",
        "ref-rig",
        "ref-run",
    } <= FIELD_TYPES
    assert {"text", "markdown", "metadata", "metrics", "kv", "table", "media", "files",
            "rig-card", "docs"} <= COMPONENTS  # fmt: skip
    assert set(BLOCKS) == {
        "ml-rl", "robotics", "robotics-policy-eval",
        "robotics-control-tuning", "robotics-field-trial",
    }  # fmt: skip


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_each_example_is_a_valid_template_document(name):
    doc = BLOCKS[name]
    assert doc["kind"] == "expnote-run-template" and doc["schema_version"] == 1
    assert doc["id"] == name and TEMPLATE_ID.match(name)
    assert isinstance(doc["version"], int) and doc["version"] >= 1
    assert set(doc) - TOP_KEYS == set(), set(doc) - TOP_KEYS
    assert not (set(doc) & RESERVED_NULL)
    assert doc.get("extends") is None or doc["extends"] in BLOCKS


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_each_template_resolves_and_is_internally_consistent(name):
    doc = _merge(BLOCKS[name], BLOCKS)
    namespace = doc.get("namespace")
    fields = {}
    for field in doc.get("fields", []):
        _check_field(field, f"{name}:{field['key']}")
        assert field["key"] not in BASE_FIELDS
        assert field["key"] not in fields, f"duplicate field {field['key']}"
        if namespace:
            assert field["key"].startswith(f"{namespace}."), field["key"]
        fields[field["key"]] = field
    for field in fields.values():
        for other in field.get("requires", []):
            assert other in fields, (field["key"], other)
    for field in doc.get("rig", {}).get("fields", []):
        _check_field(field, f"{name}:rig:{field['key']}")
    for base in doc.get("labels", {}):
        assert base in BASE_FIELDS | {"metadata"}, base
    for status in doc.get("statuses") or []:
        assert status["id"] and status.get("tone", "neutral") in {
            "neutral", "info", "ok", "warn", "bad"
        }  # fmt: skip
    ids = set()
    for section in doc["sections"]:
        assert set(section) <= SECTION_KEYS, (name, set(section) - SECTION_KEYS)
        assert SECTION_ID.match(section["id"]) and section["id"] not in ids
        ids.add(section["id"])
        assert section["component"] in COMPONENTS, section["component"]
        assert section.get("region", "main") in {"main", "after"}
        for key in _predicate_keys(section.get("when", {"present": "purpose"})):
            assert key in fields or key in BASE_FIELDS, (section["id"], key)
        opts = section.get("options", {})
        for key in opts.get("fields", []):
            assert key in fields, (name, section["id"], key)
        if "field" in opts and section["component"] in {"text", "markdown"}:
            assert opts["field"] in BASE_FIELDS
        elif "field" in opts:
            assert opts["field"] in fields, (name, section["id"], opts["field"])
        for col in opts.get("columns", []):
            assert col["type"] in FIELD_TYPES
        if section.get("editable"):
            assert opts["field"] in {"purpose", "relation", "result", "analysis"}
    for column in doc.get("list", {}).get("columns", []):
        assert set(column) <= COLUMN_KEYS
        source = column["source"]
        assert source in {"id", "status", "purpose", "relation", "result",
                          "started_at", "updated_at", "topic"} or (
            source.startswith("metadata:") and source[9:] in fields
        ), source  # fmt: skip
        assert column["col"] in {"id", "fit", "num", "text"}


def test_ml_rl_reproduces_todays_page_and_list():
    doc = _merge(BLOCKS["ml-rl"], BLOCKS)
    assert [s["id"] for s in doc["sections"]] == [
        "purpose", "relation", "result", "metadata", "wandb", "tensorboard",
        "analysis", "docs",
    ]  # fmt: skip
    assert [s["title"] for s in doc["sections"] if s["component"] == "text"] == [
        "@runs.run.purpose", "@runs.run.relation", "@runs.run.result",
    ]  # fmt: skip
    assert [c["id"] for c in doc["list"]["columns"]] == [
        "run", "status", "purpose", "relation", "result"
    ]  # fmt: skip
    assert [c["col"] for c in doc["list"]["columns"]] == [
        "id", "fit", "text", "text", "text"
    ]  # fmt: skip
    assert doc["statuses"] is None and doc["validation"] == "off"
    assert doc["namespace"] is None and doc["benchmark"] is None
    rows = {s["id"]: s.get("edit", {}).get("rows") for s in doc["sections"]}
    assert (rows["purpose"], rows["relation"], rows["result"], rows["analysis"]) == (
        4,
        4,
        3,
        12,
    )
    panels = {s["id"]: s for s in doc["sections"] if s["component"] == "metrics"}
    assert panels["wandb"]["dom_id"] == "wandb-panel"
    assert panels["tensorboard"]["dom_id"] == "tensorboard-panel"
    assert panels["wandb"]["when"] == {"present": "wandb_url"}


def test_robotics_presets_share_one_library_and_differ_only_in_sections():
    library = _merge(BLOCKS["robotics"], BLOCKS)
    assert BLOCKS["robotics"]["abstract"] is True
    base_keys = {f["key"] for f in library["fields"]}
    for name in (
        "robotics-policy-eval",
        "robotics-control-tuning",
        "robotics-field-trial",
    ):
        preset = _merge(BLOCKS[name], BLOCKS)
        assert "abstract" not in preset and preset["namespace"] == "robotics"
        assert {f["key"] for f in preset["fields"]} == base_keys
        shown = [s["id"] for s in preset["sections"]]
        for common in ("platform", "software", "media", "data", "analysis", "docs"):
            assert common in shown, (name, common)
        assert shown[:3] == ["purpose", "relation", "result"]
    control = _merge(BLOCKS["robotics-control-tuning"], BLOCKS)
    kinds = next(s for s in control["sections"] if s["id"] == "media")["options"]
    assert (
        kinds["artifact_kinds"] == ["plot", "image", "video"]
        and kinds["layout"] == "grid"
    )
    leg = next(s for s in _merge(BLOCKS["robotics-field-trial"], BLOCKS)["sections"]
               if s["id"] == "trials")  # fmt: skip
    assert leg["component"] == "table" and leg["title"][0] == "Per-leg outcomes"
    assert leg["options"]["artifact_kind"] == "trials"
    # success is stored as k/n; control metrics carry their definitions
    success = next(f for f in library["fields"] if f["key"] == "robotics.success")
    assert success["type"] == "ratio"
    step = next(f for f in library["fields"] if f["key"] == "robotics.step_response")
    assert step["requires"] == ["robotics.definitions"]


# ---- Wilson reference (§4.1) ----

Z = {0.90: 1.6448536269514722, 0.95: 1.959963984540054, 0.99: 2.5758293035489004}


def wilson(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    z = Z[level]
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def test_wilson_reference_values_match_the_doc_table():
    section = TEXT[TEXT.index("Reference values") :]
    rows = re.findall(r"^\| (\d+)/(\d+) \| ([\d.]+)–([\d.]+) \|$", section, re.M)
    assert len(rows) >= 6
    for k, n, lo, hi in rows:
        got_lo, got_hi = wilson(int(k), int(n))
        assert f"{got_lo * 100:.1f}" == lo and f"{got_hi * 100:.1f}" == hi, (k, n)


# ---- lanes (§13.3) ----


def _expand(token: str) -> list[str]:
    match = re.search(r"\{([^{}]*)\}", token)
    if not match:
        return [token]
    out: list[str] = []
    for option in match.group(1).split(","):
        out += _expand(token[: match.start()] + option + token[match.end() :])
    return out


def _lanes() -> dict[str, set[str]]:
    section = TEXT[TEXT.index("### 13.3 Lanes and exclusive ownership") :]
    lanes: dict[str, set[str]] = {}
    for line in section.splitlines():
        match = re.match(r"^\| \*\*([A-Z])\*\* [^|]*\|[^|]*\|(.*)\|$", line)
        if not match:
            continue
        owned: set[str] = set()
        for token in re.findall(r"`([^`]+)`", match.group(2).split("**except**")[0]):
            for path in _expand(token.replace("…/", "expnote/run_templates/data/")):
                if path.startswith("static/"):
                    path = f"expnote/research/{path}"
                if path.startswith("tests/research/js/") or path.startswith("tests/"):
                    owned.add(path)
                    continue
                owned.add(path)
        lanes[match.group(1)] = owned
    return lanes


def test_lanes_own_files_exclusively():
    lanes = _lanes()
    assert set(lanes) == {"A", "B", "R", "C", "D", "E"}
    seen: dict[str, str] = {}
    for lane, paths in lanes.items():
        assert paths, lane
        for path in paths:
            assert path not in seen, f"{path} owned by {seen[path]} and {lane}"
            seen[path] = lane
    # the shared files have exactly one owner each
    one_owner = {
        "expnote/db.py": "A", "expnote/cli.py": "A", "expnote/web.py": "A",
        "expnote/research/static/runs/index.js": "C",
        "expnote/research/static/runs/run-page.js": "C",
        "expnote/research/static/runs/layout.js": "C",
        "expnote/research/static/runs/runs.css": "C",
        "expnote/research/static/ui.js": "D",
        "docs/scripts/export_demo_app.py": "E",
    }  # fmt: skip
    for path, lane in one_owner.items():
        assert seen.get(path) == lane, path
        assert (ROOT / path).is_file(), f"{path} does not exist on main"


def test_frozen_files_are_not_owned_by_any_lane():
    frozen = [
        "expnote/markdown.py", "expnote/research/themes.py",
        "expnote/research/web_routes.py", "expnote/research/static/table.js",
        "expnote/research/static/image-viewer.js",
        "expnote/research/static/research.css",
        "tests/test_cli.py", "tests/test_web.py", "tests/test_runs_shell.py",
        "tests/test_markdown.py", "tests/test_run_templates_baseline.py",
        "tests/research/js/runs_baseline.mjs",
    ]  # fmt: skip
    owned = {p for paths in _lanes().values() for p in paths}
    for path in frozen:
        assert path not in owned, path
        assert (ROOT / path).is_file(), f"{path} does not exist"
    assert any(s.startswith("docs/") for s in owned), "lane E owns docs"

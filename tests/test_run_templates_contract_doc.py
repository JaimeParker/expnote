"""The run-templates contract (docs/design/run-templates.md) keeps itself honest.

It parses the `json template=<id>` examples and resolves `extends`/`use` with a small
reference implementation of the merge rules. Other test files import `TEXT`, `BLOCKS`,
`_merge`, `FIELD_TYPES` and `COMPONENTS` from here to run the examples through the
product code.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
DOC = ROOT / "docs/design/run-templates.md"
TEXT = DOC.read_text(encoding="utf-8")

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




"""Layered lookup and `extends`/`use` merge (contract 3.2, 3.3).

Layers, highest first: project (`<workspace_dir>/run-templates/`), user
(`config_home()/run-templates/`), built-in (`data/`). Everything is read at call
time (no cache), so edits show up at once and the test sandbox's home guard holds.
A broken file never raises: it becomes an entry in `Catalog.errors`, and
resolution falls to the next layer. Templates are data, never code.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from expnote.run_templates.schema import (
    DEFAULT_LIST_COLUMNS,
    ID_RE,
    MAX_DEPTH,
    TemplateError,
    semantic_problems,
    validate_merged,
    validate_raw,
)
from expnote.workspace import config_home

DEFAULT_TEMPLATE_ID = "ml-rl"
BUILTIN_DIR = Path(__file__).parent / "data"
SOURCES = ("project", "user", "builtin")
_MERGED_SEPARATELY = {"fields", "sections", "labels", "hide", "rig"}
_TEMPLATE_DIR = "run-templates"


class _Cycle(TemplateError):
    """An `extends` loop; reported as is, not wrapped by each child."""


class TemplateNotFound(LookupError):
    """No usable template has this id."""


@dataclass(frozen=True)
class Entry:
    id: str
    source: str
    shadows: str | None
    extends: str | None
    abstract: bool
    resolved: dict[str, Any]
    problems: list[str]

    def listing(self) -> dict[str, Any]:
        """The `/api/run-templates` entry (without the live-topic count)."""
        return {
            "id": self.id,
            "version": self.resolved["version"],
            "label": self.resolved["label"],
            "description": self.resolved["description"],
            "abstract": self.abstract,
            "preset": self.resolved["preset"],
            "source": self.source,
            "shadows": self.shadows,
            "extends": self.extends,
            "problems": list(self.problems),
            "resolved": copy.deepcopy(self.resolved),
        }


@dataclass
class Catalog:
    entries: dict[str, Entry] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)

    def sorted_entries(self) -> list[Entry]:
        return [self.entries[key] for key in sorted(self.entries)]

    def usable_ids(self) -> list[str]:
        return sorted(key for key, e in self.entries.items() if not e.abstract)


def layer_dirs(workspace_dir: Path | None) -> list[tuple[str, Path | None]]:
    project = workspace_dir / _TEMPLATE_DIR if workspace_dir is not None else None
    return [
        ("project", project),
        ("user", config_home() / _TEMPLATE_DIR),
        ("builtin", BUILTIN_DIR),
    ]


def _read_layer(
    source: str, directory: Path | None, errors: list[dict[str, str]]
) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    if directory is None or not directory.is_dir():
        return docs
    for path in sorted(directory.glob("*.json")):
        stem = path.stem
        if stem.startswith(".") or not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            reason = (
                "not valid UTF-8 JSON" if isinstance(exc, ValueError) else "unreadable"
            )
            errors.append({"id": stem, "source": source, "message": reason})
            continue
        if not ID_RE.match(stem):
            problems = [f"file name '{stem}' is not a valid template id"]
        else:
            problems = validate_raw(raw, stem)
        if problems:
            errors.append(
                {"id": stem, "source": source, "message": "; ".join(problems[:5])}
            )
        else:
            docs[stem] = raw
    return docs


def load_catalog(workspace_dir: Path | None) -> Catalog:
    errors: list[dict[str, str]] = []
    layers = [
        (source, _read_layer(source, directory, errors))
        for source, directory in layer_dirs(workspace_dir)
    ]
    builder = _Builder(layers)
    catalog = Catalog()
    for template_id in sorted({key for _, docs in layers for key in docs}):
        for index, (source, docs) in enumerate(layers):
            if template_id not in docs:
                continue
            try:
                merged = builder.build(template_id, index, ())
            except TemplateError as exc:
                errors.append(
                    {"id": template_id, "source": source, "message": str(exc)}
                )
                continue
            shadows = next(
                (name for name, lower in layers[index + 1 :] if template_id in lower),
                None,
            )
            resolved = normalize(merged)
            catalog.entries[template_id] = Entry(
                id=template_id,
                source=source,
                shadows=shadows,
                extends=merged.get("extends"),
                abstract=bool(merged.get("abstract", False)),
                resolved=resolved,
                problems=semantic_problems(resolved),
            )
            break
    catalog.errors = sorted(errors, key=lambda e: (e["id"], e["source"], e["message"]))
    return catalog


def catalog_with_candidate(
    workspace_dir: Path | None, raw: dict[str, Any]
) -> tuple[Entry | None, list[str]]:
    """Resolve a loose document as if it were the top layer (`validate PATH`)."""
    problems = validate_raw(raw)
    if problems:
        return None, problems
    errors: list[dict[str, str]] = []
    layers = [("candidate", {raw["id"]: raw})]
    layers += [
        (source, _read_layer(source, directory, errors))
        for source, directory in layer_dirs(workspace_dir)
    ]
    try:
        merged = _Builder(layers).build(raw["id"], 0, ())
    except TemplateError as exc:
        return None, [str(exc)]
    resolved = normalize(merged)
    entry = Entry(
        id=raw["id"],
        source="candidate",
        shadows=None,
        extends=merged.get("extends"),
        abstract=bool(merged.get("abstract", False)),
        resolved=resolved,
        problems=semantic_problems(resolved),
    )
    return entry, []


class _Builder:
    def __init__(self, layers: list[tuple[str, dict[str, dict[str, Any]]]]) -> None:
        self.layers = layers
        # node -> (merged document, number of `extends` hops below it)
        self.memo: dict[tuple[str, int], tuple[dict[str, Any], int]] = {}

    def build(
        self, template_id: str, index: int, stack: tuple[tuple[str, int], ...]
    ) -> dict[str, Any]:
        return self._build(template_id, index, stack)[0]

    def _build(
        self, template_id: str, index: int, stack: tuple[tuple[str, int], ...]
    ) -> tuple[dict[str, Any], int]:
        node = (template_id, index)
        if node in stack:
            chain = " -> ".join(
                [name for name, _ in stack[stack.index(node) :]] + [template_id]
            )
            raise _Cycle(f"extends cycle: {chain}")
        if node in self.memo:
            return self.memo[node]
        raw = self.layers[index][1][template_id]
        parent_id = raw.get("extends")
        parent, hops = None, 0
        if parent_id:
            start = index + 1 if parent_id == template_id else index
            for found in range(start, len(self.layers)):
                if parent_id in self.layers[found][1]:
                    try:
                        parent, parent_hops = self._build(
                            parent_id, found, (*stack, node)
                        )
                    except _Cycle:
                        raise
                    except TemplateError as exc:
                        raise TemplateError(f"extends '{parent_id}': {exc}") from None
                    hops = parent_hops + 1
                    break
            else:
                raise TemplateError(f"extends unknown template '{parent_id}'")
            if hops > MAX_DEPTH:
                raise TemplateError(f"extends chain is deeper than {MAX_DEPTH}")
        merged = merge(raw, parent)
        inherited = {f["key"] for f in (parent or {}).get("fields") or []}
        new_keys = {f["key"] for f in raw.get("fields") or []} - inherited
        errors = validate_merged(merged, new_keys)
        if errors:
            raise TemplateError("; ".join(errors[:5]))
        self.memo[node] = (merged, hops)
        return merged, hops


def _by_key(parent: list[dict], child: list[dict]) -> list[dict]:
    merged = {item["key"]: item for item in parent}
    order = [item["key"] for item in parent]
    for item in child:
        if item["key"] in merged:
            merged[item["key"]] = {**merged[item["key"]], **item}
        else:
            merged[item["key"]] = item
            order.append(item["key"])
    return [copy.deepcopy(merged[key]) for key in order]


def merge(child: dict[str, Any], parent: dict[str, Any] | None) -> dict[str, Any]:
    """Apply `extends` (contract 3.2). `child` is raw, `parent` already merged."""
    if parent is None:
        out = copy.deepcopy(child)
        if any("use" in s for s in child.get("sections") or []):
            raise TemplateError("sections: 'use' needs a template that extends another")
        return out
    out = copy.deepcopy(parent)
    out.pop("abstract", None)
    for key, value in child.items():
        if key not in _MERGED_SEPARATELY:
            out[key] = copy.deepcopy(value)
    if "labels" in child or "labels" in parent:
        out["labels"] = {**(parent.get("labels") or {}), **(child.get("labels") or {})}
    if "hide" in child or "hide" in parent:
        out["hide"] = sorted(
            set(parent.get("hide") or []) | set(child.get("hide") or [])
        )
    if "fields" in child or "fields" in parent:
        out["fields"] = _by_key(parent.get("fields") or [], child.get("fields") or [])
    if "rig" in child or "rig" in parent:
        rig = {**(parent.get("rig") or {}), **(child.get("rig") or {})}
        rig["fields"] = _by_key(
            (parent.get("rig") or {}).get("fields") or [],
            (child.get("rig") or {}).get("fields") or [],
        )
        out["rig"] = rig
    if child.get("sections") is not None:
        library = {s["id"]: s for s in parent.get("sections") or []}
        sections = []
        for index, entry in enumerate(child["sections"]):
            if "use" not in entry:
                sections.append(copy.deepcopy(entry))
                continue
            if entry["use"] not in library:
                raise TemplateError(
                    f"sections[{index}]: use '{entry['use']}' is not a section "
                    "of the parent"
                )
            base = copy.deepcopy(library[entry["use"]])
            over = {k: copy.deepcopy(v) for k, v in entry.items() if k != "use"}
            options = {**base.get("options", {}), **over.pop("options", {})}
            base.update(over)
            if options or "options" in base:
                base["options"] = options
            sections.append(base)
        out["sections"] = sections
    return out


def normalize(merged: dict[str, Any]) -> dict[str, Any]:
    """The resolved template: every key of contract 3.1 except abstract/extends."""
    out: dict[str, Any] = {
        "kind": merged["kind"],
        "schema_version": merged["schema_version"],
        "id": merged["id"],
        "version": merged["version"],
        "label": merged["label"],
        "description": merged.get("description"),
        "preset": merged.get("preset"),
        "namespace": merged.get("namespace"),
        "validation": merged.get("validation", "warn"),
        "labels": dict(sorted((merged.get("labels") or {}).items())),
        "hide": list(merged.get("hide") or []),
        "statuses": merged.get("statuses"),
        "fields": merged.get("fields") or [],
        "list": merged.get("list") or {"columns": copy.deepcopy(DEFAULT_LIST_COLUMNS)},
        "sections": merged.get("sections") or [],
        "benchmark": merged.get("benchmark"),
        "projection": merged.get("projection"),
        "rig": {"fields": (merged.get("rig") or {}).get("fields") or []},
    }
    for key in sorted(merged):
        if key.startswith("x-"):
            out[key] = merged[key]
    return out


def resolve(template_id: str | None, workspace_dir: Path | None) -> Entry:
    """The entry for `template_id` (None/'' = the default); abstract ones too."""
    wanted = template_id or DEFAULT_TEMPLATE_ID
    catalog = load_catalog(workspace_dir)
    return entry_or_error(catalog, wanted)


def entry_or_error(catalog: Catalog, wanted: str) -> Entry:
    entry = catalog.entries.get(wanted)
    if entry is not None:
        return entry
    for error in catalog.errors:
        if error["id"] == wanted:
            raise TemplateNotFound(
                f"template '{wanted}' could not be loaded ({error['source']}): "
                f"{error['message']}"
            )
    raise TemplateNotFound(
        f"unknown template '{wanted}'; available: {', '.join(catalog.usable_ids())}"
    )

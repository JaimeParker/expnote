"""Load and validate one template document (contract section 3).

Three levels, each returning human-readable messages:

* `validate_raw`: one JSON document by itself. Unknown keys are rejected (like
  `themes.normalize_tokens`); a child preset may leave out what it inherits.
* `validate_merged`: the document after `extends`/`use` are applied; it must be
  complete (every field typed, every section has a component, ids unique).
* `semantic_problems`: references that do not line up (an unknown field type, a
  section naming an undeclared field). These never block loading.
"""

from __future__ import annotations

import re
from typing import Any

from expnote.run_templates.fields import is_field_type

KIND = "expnote-run-template"
SCHEMA_VERSION = 1
MAX_DEPTH = 8

ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,47}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
COLUMN_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
SECTION_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
COMPONENT_RE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*$")
DOM_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")

BASE_FIELDS = ("purpose", "relation", "result", "analysis", "metadata", "status")
# Metadata keys that would shadow a base field (contract 2.1).
FORBIDDEN_KEYS = {"purpose", "relation", "result", "analysis", "status", "id"}
EDITABLE_BASE = {"purpose", "relation", "result", "analysis"}
TOP_KEYS = {
    "kind", "schema_version", "id", "version", "label", "description", "extends",
    "abstract", "preset", "namespace", "validation", "labels", "hide", "statuses",
    "fields", "list", "sections", "benchmark", "projection", "rig",
}  # fmt: skip
RESERVED_NULL = {"compare", "adapters", "field_types"}
TONES = {"neutral", "info", "ok", "warn", "bad"}
FIELD_KEYS = {
    "key", "type", "label", "help", "unit", "values", "item", "columns",
    "required", "requires",
}  # fmt: skip
NESTED_COLUMN_KEYS = {"key", "type", "label", "unit", "values", "item"}
LIST_COLUMN_KEYS = {"id", "source", "label", "col", "render"}
LIST_COLUMN_SOURCES = {
    "id", "status", "purpose", "relation", "result", "started_at", "updated_at",
    "topic",
}  # fmt: skip
COL_HINTS = {"id", "fit", "num", "text"}
SECTION_KEYS = {
    "id", "component", "v", "title", "region", "dom_id", "when", "editable",
    "edit", "options", "use",
}  # fmt: skip
PREDICATES = {"present", "absent", "equals", "any", "all"}

# The run list a template gets when neither it nor a parent declares one.
DEFAULT_LIST_COLUMNS = [
    {
        "id": cid,
        "source": cid_src,
        "label": f"@runs.table.{cid}",
        "col": col,
        "render": render,
    }
    for cid, cid_src, col, render in (
        ("run", "id", "id", "run-link"),
        ("status", "status", "fit", "status"),
        ("purpose", "purpose", "text", "math-text"),
        ("relation", "relation", "text", "math-text"),
        ("result", "result", "text", "math-text"),
    )
]


class TemplateError(ValueError):
    """A template that cannot be loaded or resolved (one message, no paths)."""


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_label(value: Any) -> bool:
    if isinstance(value, str):
        return True
    if isinstance(value, list):
        return 1 <= len(value) <= 2 and all(isinstance(item, str) for item in value)
    if isinstance(value, dict):
        return (
            bool(value)
            and set(value) <= {"en", "zh", "mixed"}
            and all(isinstance(item, str) for item in value.values())
        )
    return False


def _check_label(errors: list[str], where: str, value: Any) -> None:
    if not is_label(value):
        errors.append(f"{where} must be a string, [en, zh] or {{en, zh, mixed}}")


def _unknown(errors: list[str], where: str, doc: dict, allowed: set[str]) -> None:
    for key in doc:
        if key not in allowed:
            errors.append(f"{where}unknown key '{key}'")


# ---- raw document -----------------------------------------------------------


def validate_raw(doc: Any, expected_id: str | None = None) -> list[str]:
    if not isinstance(doc, dict):
        return ["template must be a JSON object"]
    errors: list[str] = []
    for key in doc:
        if key in RESERVED_NULL:
            if doc[key] is not None:
                errors.append(f"key '{key}' is reserved and must be null")
        elif key not in TOP_KEYS and not key.startswith("x-"):
            errors.append(f"unknown key '{key}'")
    if doc.get("kind") != KIND:
        errors.append(f"kind must be '{KIND}'")
    if doc.get("schema_version") != SCHEMA_VERSION or not _int(
        doc.get("schema_version")
    ):
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    ident = doc.get("id")
    if not isinstance(ident, str) or not ID_RE.match(ident):
        errors.append("id must match ^[a-z][a-z0-9_-]{0,47}$")
    elif expected_id is not None and ident != expected_id:
        errors.append(f"id '{ident}' must equal the file name '{expected_id}'")
    if not _int(doc.get("version")) or doc["version"] < 1:
        errors.append("version must be an integer >= 1")
    if "label" not in doc:
        errors.append("label is required")
    else:
        _check_label(errors, "label", doc["label"])
    if doc.get("description") is not None:
        _check_label(errors, "description", doc["description"])
    extends = doc.get("extends")
    if extends is not None and not (isinstance(extends, str) and ID_RE.match(extends)):
        errors.append("extends must be a template id or null")
    if "abstract" in doc and not isinstance(doc["abstract"], bool):
        errors.append("abstract must be true or false")
    if doc.get("preset") is not None and not isinstance(doc["preset"], str):
        errors.append("preset must be a string")
    namespace = doc.get("namespace")
    if namespace is not None and not (
        isinstance(namespace, str) and COLUMN_KEY_RE.match(namespace)
    ):
        errors.append("namespace must be a lowercase key prefix or null")
    if "validation" in doc and doc["validation"] not in ("warn", "off"):
        errors.append("validation must be 'warn' or 'off'")
    _raw_labels(errors, doc.get("labels"))
    _raw_hide(errors, doc.get("hide"))
    _raw_statuses(errors, doc.get("statuses"))
    _raw_fields(errors, "fields", doc.get("fields"))
    _raw_list(errors, doc.get("list"))
    _raw_sections(errors, doc.get("sections"))
    _raw_benchmark(errors, doc.get("benchmark"))
    if doc.get("projection") is not None and not isinstance(doc["projection"], dict):
        errors.append("projection must be an object or null")
    rig = doc.get("rig")
    if rig is not None:
        if not isinstance(rig, dict):
            errors.append("rig must be an object")
        else:
            _unknown(errors, "rig: ", rig, {"fields"})
            _raw_fields(errors, "rig.fields", rig.get("fields"))
    return errors


def _raw_labels(errors: list[str], labels: Any) -> None:
    if labels is None:
        return
    if not isinstance(labels, dict):
        errors.append("labels must be an object")
        return
    for key, value in labels.items():
        if key not in BASE_FIELDS:
            errors.append(f"labels: '{key}' is not a base field")
        else:
            _check_label(errors, f"labels.{key}", value)


def _raw_hide(errors: list[str], hide: Any) -> None:
    if hide is None:
        return
    if not isinstance(hide, list):
        errors.append("hide must be a list of base fields")
        return
    for key in hide:
        if key not in BASE_FIELDS:
            errors.append(f"hide: '{key}' is not a base field")


def _raw_statuses(errors: list[str], statuses: Any) -> None:
    if statuses is None:
        return
    if not isinstance(statuses, list):
        errors.append("statuses must be a list or null")
        return
    seen: set[str] = set()
    for index, status in enumerate(statuses):
        where = f"statuses[{index}]"
        if not isinstance(status, dict):
            errors.append(f"{where} must be an object")
            continue
        _unknown(errors, f"{where}: ", status, {"id", "label", "tone"})
        sid = status.get("id")
        if not isinstance(sid, str) or not sid:
            errors.append(f"{where}.id must be a non-empty string")
        elif sid in seen:
            errors.append(f"{where}: duplicate status '{sid}'")
        else:
            seen.add(sid)
        if "label" in status:
            _check_label(errors, f"{where}.label", status["label"])
        if "tone" in status and status["tone"] not in TONES:
            errors.append(f"{where}.tone must be one of {', '.join(sorted(TONES))}")


def _raw_values(errors: list[str], where: str, values: Any) -> None:
    if not isinstance(values, list) or not values:
        errors.append(f"{where}.values must be a non-empty list")
        return
    for item in values:
        if isinstance(item, str):
            continue
        if not (isinstance(item, dict) and isinstance(item.get("id"), str)):
            errors.append(f"{where}.values entries must be strings or {{id, label}}")
            return
        _unknown(errors, f"{where}.values: ", item, {"id", "label"})
        if "label" in item:
            _check_label(errors, f"{where}.values.label", item["label"])


def _raw_field(errors: list[str], where: str, field: Any, *, nested: bool) -> None:
    if not isinstance(field, dict):
        errors.append(f"{where} must be an object")
        return
    _unknown(errors, f"{where}: ", field, NESTED_COLUMN_KEYS if nested else FIELD_KEYS)
    key = field.get("key")
    pattern = COLUMN_KEY_RE if nested else KEY_RE
    if not isinstance(key, str) or not pattern.match(key):
        errors.append(f"{where}.key is not a valid key")
    elif not nested and key in FORBIDDEN_KEYS:
        errors.append(f"{where}.key '{key}' is a base field name")
    if "type" in field and not isinstance(field["type"], str):
        errors.append(f"{where}.type must be a string")
    for name in ("label", "help"):
        if name in field:
            _check_label(errors, f"{where}.{name}", field[name])
    if "unit" in field and not isinstance(field["unit"], str):
        errors.append(f"{where}.unit must be a string")
    if "values" in field:
        _raw_values(errors, where, field["values"])
    if "item" in field and not isinstance(field["item"], str):
        errors.append(f"{where}.item must be a type id")
    if "columns" in field:
        columns = field["columns"]
        if not isinstance(columns, list) or not columns:
            errors.append(f"{where}.columns must be a non-empty list")
        else:
            for index, column in enumerate(columns):
                _raw_field(errors, f"{where}.columns[{index}]", column, nested=True)
    if "required" in field and not isinstance(field["required"], bool):
        errors.append(f"{where}.required must be true or false")
    if "requires" in field:
        requires = field["requires"]
        if not isinstance(requires, list) or not all(
            isinstance(k, str) and KEY_RE.match(k) for k in requires
        ):
            errors.append(f"{where}.requires must be a list of keys")


def _raw_fields(errors: list[str], name: str, fields: Any) -> None:
    if fields is None:
        return
    if not isinstance(fields, list):
        errors.append(f"{name} must be a list")
        return
    seen: set[str] = set()
    for index, field in enumerate(fields):
        _raw_field(errors, f"{name}[{index}]", field, nested=False)
        key = field.get("key") if isinstance(field, dict) else None
        if isinstance(key, str):
            if key in seen:
                errors.append(f"{name}[{index}]: duplicate key '{key}'")
            seen.add(key)


def _raw_list(errors: list[str], listing: Any) -> None:
    if listing is None:
        return
    if not isinstance(listing, dict):
        errors.append("list must be an object")
        return
    _unknown(errors, "list: ", listing, {"columns"})
    columns = listing.get("columns")
    if not isinstance(columns, list):
        errors.append("list.columns must be a list")
        return
    seen: set[str] = set()
    for index, column in enumerate(columns):
        where = f"list.columns[{index}]"
        if not isinstance(column, dict):
            errors.append(f"{where} must be an object")
            continue
        _unknown(errors, f"{where}: ", column, LIST_COLUMN_KEYS)
        cid = column.get("id")
        if not isinstance(cid, str) or not SECTION_ID_RE.match(cid):
            errors.append(f"{where}.id is not a valid id")
        elif cid in seen:
            errors.append(f"{where}: duplicate id '{cid}'")
        else:
            seen.add(cid)
        source = column.get("source")
        if not isinstance(source, str) or not (
            source in LIST_COLUMN_SOURCES
            or (source.startswith("metadata:") and KEY_RE.match(source[9:]))
        ):
            errors.append(f"{where}.source is not a valid source")
        if "label" not in column:
            errors.append(f"{where}.label is required")
        else:
            _check_label(errors, f"{where}.label", column["label"])
        if "col" in column and column["col"] not in COL_HINTS:
            errors.append(f"{where}.col must be one of {', '.join(sorted(COL_HINTS))}")
        if "render" in column and not isinstance(column["render"], str):
            errors.append(f"{where}.render must be a string")


def _predicate_errors(errors: list[str], where: str, when: Any) -> None:
    if not (isinstance(when, dict) and len(when) == 1):
        errors.append(f"{where} must be an object with one predicate")
        return
    ((name, arg),) = when.items()
    if name not in PREDICATES:
        errors.append(f"{where}: unknown predicate '{name}'")
    elif name in {"present", "absent"}:
        if not isinstance(arg, str):
            errors.append(f"{where}.{name} must be a key")
    elif name == "equals":
        if not (isinstance(arg, list) and len(arg) == 2 and isinstance(arg[0], str)):
            errors.append(f"{where}.equals must be [key, value]")
    elif not isinstance(arg, list) or not arg:
        errors.append(f"{where}.{name} must be a non-empty list of predicates")
    else:
        for index, item in enumerate(arg):
            _predicate_errors(errors, f"{where}.{name}[{index}]", item)


def _raw_sections(errors: list[str], sections: Any) -> None:
    if sections is None:
        return
    if not isinstance(sections, list):
        errors.append("sections must be a list")
        return
    for index, section in enumerate(sections):
        where = f"sections[{index}]"
        if not isinstance(section, dict):
            errors.append(f"{where} must be an object")
            continue
        _unknown(errors, f"{where}: ", section, SECTION_KEYS)
        if "use" in section:
            if not isinstance(section["use"], str):
                errors.append(f"{where}.use must be a section id")
        else:
            if not isinstance(section.get("id"), str):
                errors.append(f"{where}.id is required")
            if not isinstance(section.get("component"), str):
                errors.append(f"{where}.component is required")
        if "id" in section and not (
            isinstance(section["id"], str) and SECTION_ID_RE.match(section["id"])
        ):
            errors.append(f"{where}.id is not a valid id")
        if "component" in section and not (
            isinstance(section["component"], str)
            and COMPONENT_RE.match(section["component"])
        ):
            errors.append(f"{where}.component is not a valid component id")
        if "v" in section and not (_int(section["v"]) and section["v"] >= 1):
            errors.append(f"{where}.v must be an integer >= 1")
        if section.get("title") is not None and "title" in section:
            _check_label(errors, f"{where}.title", section["title"])
        if "region" in section and section["region"] not in ("main", "after"):
            errors.append(f"{where}.region must be 'main' or 'after'")
        if "dom_id" in section and not (
            isinstance(section["dom_id"], str) and DOM_ID_RE.match(section["dom_id"])
        ):
            errors.append(f"{where}.dom_id is not a valid DOM id")
        if "when" in section:
            _predicate_errors(errors, f"{where}.when", section["when"])
        if "editable" in section and not isinstance(section["editable"], bool):
            errors.append(f"{where}.editable must be true or false")
        if "edit" in section:
            edit = section["edit"]
            if not isinstance(edit, dict):
                errors.append(f"{where}.edit must be an object")
            else:
                _unknown(errors, f"{where}.edit: ", edit, {"rows"})
                if "rows" in edit and not (_int(edit["rows"]) and edit["rows"] >= 1):
                    errors.append(f"{where}.edit.rows must be an integer >= 1")
        if "options" in section and not isinstance(section["options"], dict):
            errors.append(f"{where}.options must be an object")


def _raw_benchmark(errors: list[str], benchmark: Any) -> None:
    if benchmark is None:
        return
    if not isinstance(benchmark, dict):
        errors.append("benchmark must be an object or null")
        return
    _unknown(errors, "benchmark: ", benchmark, {"row_label", "col_label"})
    for name in ("row_label", "col_label"):
        if name not in benchmark:
            errors.append(f"benchmark.{name} is required")
        else:
            _check_label(errors, f"benchmark.{name}", benchmark[name])


# ---- merged document ----------------------------------------------------------


def validate_merged(
    doc: dict[str, Any], new_keys: set[str] | None = None
) -> list[str]:
    """`new_keys` are the field keys this template adds over its parent; the
    namespace rule applies to those only (None: to every field)."""
    errors: list[str] = []
    namespace = doc.get("namespace")
    for where, fields in (
        ("fields", doc.get("fields") or []),
        ("rig.fields", (doc.get("rig") or {}).get("fields") or []),
    ):
        for index, field in enumerate(fields):
            label = f"{where}[{index}] '{field.get('key')}'"
            if "type" not in field:
                errors.append(f"{label}: type is required")
            if field.get("type") == "enum" and "values" not in field:
                errors.append(f"{label}: enum needs values")
            if field.get("type") in {"table", "kv"} and "columns" not in field:
                errors.append(f"{label}: {field['type']} needs columns")
            if field.get("type") == "list" and "item" not in field:
                errors.append(f"{label}: list needs item")
            for column in field.get("columns") or []:
                if "type" not in column:
                    errors.append(f"{label}: column '{column.get('key')}' needs a type")
                elif column["type"] == "enum" and "values" not in column:
                    errors.append(
                        f"{label}: enum column '{column['key']}' needs values"
                    )
                elif column["type"] == "list" and "item" not in column:
                    errors.append(f"{label}: list column '{column['key']}' needs item")
            if (
                where == "fields"
                and namespace
                and (new_keys is None or field.get("key") in new_keys)
                and not str(field.get("key")).startswith(f"{namespace}.")
            ):
                errors.append(f"{label}: key must start with '{namespace}.'")
    seen: set[str] = set()
    for index, section in enumerate(doc.get("sections") or []):
        where = f"sections[{index}]"
        if "id" not in section or "component" not in section:
            errors.append(f"{where}: id and component are required")
            continue
        if section["id"] in seen:
            errors.append(f"{where}: duplicate section id '{section['id']}'")
        seen.add(section["id"])
    if not doc.get("sections") and not doc.get("abstract"):
        errors.append("sections must list at least one section")
    return errors


# ---- semantic problems --------------------------------------------------------


def _predicate_keys(when: dict) -> list[str]:
    ((name, arg),) = when.items()
    if name in {"present", "absent"}:
        return [arg]
    if name == "equals":
        return [arg[0]]
    return [key for item in arg for key in _predicate_keys(item)]


def semantic_problems(doc: dict[str, Any]) -> list[str]:
    """References in a merged template that do not line up (never fatal)."""
    problems: list[str] = []
    fields = {f["key"]: f for f in doc.get("fields") or []}
    known = set(fields) | set(BASE_FIELDS)
    for where, items in (
        ("field", doc.get("fields") or []),
        ("rig field", (doc.get("rig") or {}).get("fields") or []),
    ):
        for field in items:
            if not is_field_type(field.get("type")):
                problems.append(
                    f"{where} '{field['key']}': unknown type '{field.get('type')}'"
                )
            if field.get("type") == "list" and not is_field_type(field.get("item")):
                problems.append(
                    f"{where} '{field['key']}': unknown item type '{field.get('item')}'"
                )
            for column in field.get("columns") or []:
                if not is_field_type(column.get("type")):
                    problems.append(
                        f"{where} '{field['key']}': column '{column['key']}' "
                        f"has unknown type '{column.get('type')}'"
                    )
    for field in fields.values():
        for other in field.get("requires") or []:
            if other not in fields:
                problems.append(
                    f"field '{field['key']}': requires undeclared field '{other}'"
                )
    for column in (doc.get("list") or {}).get("columns") or []:
        source = column["source"]
        if source.startswith("metadata:") and source[9:] not in fields:
            problems.append(
                f"list column '{column['id']}': undeclared field '{source[9:]}'"
            )
    for section in doc.get("sections") or []:
        sid = section["id"]
        if "when" in section:
            for key in _predicate_keys(section["when"]):
                if key not in known:
                    problems.append(
                        f"section '{sid}': when uses undeclared field '{key}'"
                    )
        options = section.get("options") or {}
        for key in options.get("fields") or []:
            if key not in fields:
                problems.append(f"section '{sid}': undeclared field '{key}'")
        field = options.get("field")
        if isinstance(field, str):
            if section["component"] in {"text", "markdown"}:
                if field not in BASE_FIELDS:
                    problems.append(f"section '{sid}': '{field}' is not a base field")
            elif field not in fields:
                problems.append(f"section '{sid}': undeclared field '{field}'")
        if section.get("editable") and field not in EDITABLE_BASE:
            problems.append(
                f"section '{sid}': only purpose, relation, result and analysis "
                "are editable"
            )
    return problems

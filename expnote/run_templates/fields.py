"""Field type registry (contract section 4).

A type only *validates* and *formats* a stored value; it never rewrites it (a
numeric string stays a string in `metadata_json`). `validate` returns
human-readable problems (`[]` = ok); `format` returns plain text for
`en | zh | mixed` and never raises. The JS twin is `static/runs/field-types.js`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite, sqrt
from typing import Any

FieldDef = dict[str, Any]

LANGS = ("en", "zh", "mixed")
_ID = re.compile(r"^[a-z][a-z0-9-]*$")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
_WILSON_Z = {0.90: 1.644854, 0.95: 1.959964, 0.99: 2.575829}
_CI_METHODS = ("wilson",)


@dataclass(frozen=True)
class FieldType:
    id: str
    validate: Callable[[Any, FieldDef], list[str]]
    format: Callable[[Any, FieldDef, str], str]


_REGISTRY: dict[str, FieldType] = {}


def register_field_type(ft: FieldType) -> None:
    if not _ID.match(ft.id):
        raise ValueError(f"invalid field type id: {ft.id!r}")
    if ft.id in _REGISTRY:
        raise ValueError(f"field type already registered: {ft.id}")
    _REGISTRY[ft.id] = ft


def get_field_type(type_id: str) -> FieldType:
    """Unknown ids give the `json` type; `is_field_type` tells them apart."""
    return _REGISTRY.get(type_id) or _REGISTRY["json"]


def is_field_type(type_id: object) -> bool:
    return isinstance(type_id, str) and type_id in _REGISTRY


def field_types() -> list[FieldType]:
    return [_REGISTRY[key] for key in sorted(_REGISTRY)]


# ---- labels (contract 3.1) --------------------------------------------------


def resolve_label(label: Any, lang: str = "en") -> str:
    """A Label as text for `lang`. `@catalog.key` strings come back unchanged."""
    if label is None:
        return ""
    if isinstance(label, str):
        return label
    if isinstance(label, list):
        if not label:
            return ""
        if lang == "zh" and len(label) > 1:
            return str(label[1])
        return str(label[0])
    if isinstance(label, dict):
        if lang in label:
            return str(label[lang])
        if lang == "mixed" and "mixed" not in label and "en" in label:
            return str(label["en"])
        if "en" in label:
            return str(label["en"])
        return str(next(iter(label.values()), ""))
    return str(label)


# ---- helpers ----------------------------------------------------------------


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value: Any) -> int | float | None:
    """A number from a JSON number or a numeric string; None otherwise."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            return int(text)
        except ValueError:
            pass
        try:
            number = float(text)
        except ValueError:
            return None
        return number if isfinite(number) else None
    return None


def _whole(number: int | float | None) -> bool:
    return number is not None and (
        isinstance(number, int) or float(number).is_integer()
    )


def format_number(number: int | float) -> str:
    if isinstance(number, float):
        if number.is_integer() and abs(number) < 1e15:
            return str(int(number))
        return repr(number)
    return str(number)


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _plain(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, int | float):
        number = _number(value)
        return format_number(number) if number is not None else _json_text(value)
    return _json_text(value)


def _value_ids(fd: FieldDef) -> list[str]:
    ids = []
    for item in fd.get("values") or []:
        ids.append(str(item["id"]) if isinstance(item, dict) else str(item))
    return ids


def _value_label(fd: FieldDef, value: Any, lang: str) -> str:
    for item in fd.get("values") or []:
        if isinstance(item, dict) and item.get("id") == value:
            return resolve_label(item.get("label", value), lang)
    return str(value)


def _with_unit(text: str, fd: FieldDef) -> str:
    unit = fd.get("unit")
    return f"{text} {unit}" if unit and text else text


def _column_def(column: FieldDef) -> FieldDef:
    return column if "type" in column else {**column, "type": "json"}


def _type_of(fd: FieldDef) -> FieldType:
    return get_field_type(str(fd.get("type", "json")))


def format_value(value: Any, fd: FieldDef, lang: str = "en") -> str:
    """Plain text for one stored value of field `fd` (never raises)."""
    try:
        return _type_of(fd).format(value, fd, lang)
    except Exception:  # a third-party type must not break a page or a command
        return _plain(value)


def validate_value(value: Any, fd: FieldDef) -> list[str]:
    try:
        return _type_of(fd).validate(value, fd)
    except Exception as exc:  # pragma: no cover - defensive
        return [f"could not be checked: {exc}"]


# ---- scalar types -----------------------------------------------------------


def _ok(value: Any, fd: FieldDef) -> list[str]:
    return []


def _text_validate(value: Any, fd: FieldDef) -> list[str]:
    return [] if isinstance(value, str) else ["must be a string"]


def _text_format(value: Any, fd: FieldDef, lang: str) -> str:
    return _plain(value)


def _int_validate(value: Any, fd: FieldDef) -> list[str]:
    number = _number(value)
    return [] if _whole(number) else ["must be a whole number"]


def _float_validate(value: Any, fd: FieldDef) -> list[str]:
    return [] if _number(value) is not None else ["must be a number"]


def _number_format(value: Any, fd: FieldDef, lang: str) -> str:
    number = _number(value)
    if number is None:
        return _plain(value)
    return _with_unit(format_number(number), fd)


def _bool_validate(value: Any, fd: FieldDef) -> list[str]:
    return [] if isinstance(value, bool) else ["must be true or false"]


def _bool_format(value: Any, fd: FieldDef, lang: str) -> str:
    if not isinstance(value, bool):
        return _plain(value)
    if lang == "zh":
        return "是" if value else "否"
    return "yes" if value else "no"


def _enum_validate(value: Any, fd: FieldDef) -> list[str]:
    ids = _value_ids(fd)
    if isinstance(value, str) and value in ids:
        return []
    return [f"must be one of: {', '.join(ids)}"]


def _enum_format(value: Any, fd: FieldDef, lang: str) -> str:
    return _value_label(fd, value, lang) if isinstance(value, str) else _plain(value)


def _parse_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
        return True
    except ValueError:
        pass
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _date_validate(value: Any, fd: FieldDef) -> list[str]:
    if isinstance(value, str) and _parse_date(value):
        return []
    return ["must be YYYY-MM-DD or an ISO-8601 timestamp"]


def _url_validate(value: Any, fd: FieldDef) -> list[str]:
    if isinstance(value, str) and _URL.match(value):
        return []
    return ["must be an http(s) URL"]


# ---- structured types -------------------------------------------------------


def _qty_validate(value: Any, fd: FieldDef) -> list[str]:
    if not isinstance(value, dict):
        return ['must be an object {"value": number, "unit": string}']
    problems = []
    number = value.get("value")
    if isinstance(number, bool) or not isinstance(number, int | float):
        problems.append("value must be a number")
    if not isinstance(value.get("unit"), str):
        problems.append("unit must be a string")
    return problems


def _qty_format(value: Any, fd: FieldDef, lang: str) -> str:
    if not isinstance(value, dict) or _number(value.get("value")) is None:
        return _plain(value)
    text = format_number(_number(value["value"]))  # type: ignore[arg-type]
    unit = value.get("unit")
    return f"{text} {unit}" if isinstance(unit, str) and unit else text


def wilson_interval(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """Wilson score interval (contract 4.1); `n` must be positive."""
    z = _WILSON_Z[level]
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def _ratio_validate(value: Any, fd: FieldDef) -> list[str]:
    if not isinstance(value, dict):
        return ['must be an object {"k": int, "n": int}']
    problems = []
    k, n = value.get("k"), value.get("n")
    if not _is_int(k) or not _is_int(n) or k < 0 or n < 0:
        problems.append("k and n must be non-negative integers")
    elif k > n:
        problems.append("k must not exceed n")
    method = value.get("ci_method")
    if method is not None and method not in _CI_METHODS:
        problems.append("ci_method must be wilson")
    level = value.get("ci_level")
    if level is not None and level not in _WILSON_Z:
        problems.append("ci_level must be 0.90, 0.95 or 0.99")
    return problems


def _ratio_format(value: Any, fd: FieldDef, lang: str) -> str:
    if not isinstance(value, dict):
        return _plain(value)
    k, n = value.get("k"), value.get("n")
    if not _is_int(k) or not _is_int(n) or not 0 <= k <= n:
        return _plain(value)
    level = value.get("ci_level", 0.95)
    if n == 0 or value.get("ci_method", "wilson") not in _CI_METHODS:
        return f"{k}/{n}"
    if level not in _WILSON_Z:
        return f"{k}/{n}"
    p = k / n
    lo, hi = wilson_interval(k, n, level)
    return (
        f"{k}/{n} = {100 * p:.1f}% (Wilson {level * 100:.0f}% CI "
        f"{100 * lo:.1f}–{100 * hi:.1f}%)"
    )


def _item_def(fd: FieldDef) -> FieldDef:
    return {"type": fd.get("item", "json")}


def _list_validate(value: Any, fd: FieldDef) -> list[str]:
    if not isinstance(value, list):
        return ["must be a list"]
    item = _item_def(fd)
    return [
        f"[{index}]: {problem}"
        for index, entry in enumerate(value)
        for problem in validate_value(entry, item)
    ]


def _list_format(value: Any, fd: FieldDef, lang: str) -> str:
    if not isinstance(value, list):
        return _plain(value)
    item = _item_def(fd)
    return ", ".join(format_value(entry, item, lang) for entry in value)


def _pairs(value: dict, columns: list[FieldDef], lang: str) -> list[str]:
    known = {column["key"] for column in columns if "key" in column}
    out = []
    for column in columns:
        key = column.get("key")
        if key in value and value[key] is not None:
            label = resolve_label(column.get("label", key), lang)
            out.append(
                f"{label}: {format_value(value[key], _column_def(column), lang)}"
            )
    for key in sorted(set(value) - known):
        out.append(f"{key}: {_plain(value[key])}")
    return out


def _cells_problems(value: dict, columns: list[FieldDef], prefix: str) -> list[str]:
    problems = []
    for column in columns:
        key = column.get("key")
        if key in value and value[key] is not None:
            problems += [
                f"{prefix}{key}: {problem}"
                for problem in validate_value(value[key], _column_def(column))
            ]
    return problems


def _kv_validate(value: Any, fd: FieldDef) -> list[str]:
    if not isinstance(value, dict):
        return ["must be an object"]
    return _cells_problems(value, fd.get("columns") or [], "")


def _kv_format(value: Any, fd: FieldDef, lang: str) -> str:
    if not isinstance(value, dict):
        return _plain(value)
    return "; ".join(_pairs(value, fd.get("columns") or [], lang))


def _table_validate(value: Any, fd: FieldDef) -> list[str]:
    if not isinstance(value, list):
        return ["must be a list of rows"]
    problems = []
    for index, row in enumerate(value, start=1):
        if not isinstance(row, dict):
            problems.append(f"row {index}: must be an object")
            continue
        problems += _cells_problems(row, fd.get("columns") or [], f"row {index}: ")
    return problems


def _table_format(value: Any, fd: FieldDef, lang: str) -> str:
    if not isinstance(value, list):
        return _plain(value)
    columns = fd.get("columns") or []
    return "\n".join(
        ", ".join(_pairs(row, columns, lang)) if isinstance(row, dict) else _plain(row)
        for row in value
    )


def _ref_rig_validate(value: Any, fd: FieldDef) -> list[str]:
    if (
        isinstance(value, dict)
        and isinstance(value.get("id"), str)
        and value["id"]
        and _is_int(value.get("rev"))
        and value["rev"] >= 1
    ):
        return []
    return ['must be {"id": rig id, "rev": revision >= 1}']


def _ref_rig_format(value: Any, fd: FieldDef, lang: str) -> str:
    if _ref_rig_validate(value, fd):
        return _plain(value)
    return f"{value['id']}@{value['rev']}"


def _run_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.startswith("[[") and text.endswith("]]"):
        text = text[2:-2].strip()
    return text or None


def _ref_run_validate(value: Any, fd: FieldDef) -> list[str]:
    return [] if _run_id(value) else ["must be a run id or [[run-id]]"]


def _ref_run_format(value: Any, fd: FieldDef, lang: str) -> str:
    return _run_id(value) or _plain(value)


def _json_format(value: Any, fd: FieldDef, lang: str) -> str:
    return _json_text(value)


for _ft in (
    FieldType("scalar", _ok, _text_format),
    FieldType("text", _text_validate, _text_format),
    FieldType("longtext", _text_validate, _text_format),
    FieldType("int", _int_validate, _number_format),
    FieldType("float", _float_validate, _number_format),
    FieldType("bool", _bool_validate, _bool_format),
    FieldType("enum", _enum_validate, _enum_format),
    FieldType("date", _date_validate, _text_format),
    FieldType("url", _url_validate, _text_format),
    FieldType("path", _text_validate, _text_format),
    FieldType("qty", _qty_validate, _qty_format),
    FieldType("ratio", _ratio_validate, _ratio_format),
    FieldType("list", _list_validate, _list_format),
    FieldType("kv", _kv_validate, _kv_format),
    FieldType("table", _table_validate, _table_format),
    FieldType("ref-rig", _ref_rig_validate, _ref_rig_format),
    FieldType("ref-run", _ref_run_validate, _ref_run_format),
    FieldType("json", _ok, _json_format),
):
    register_field_type(_ft)

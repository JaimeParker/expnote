"""Field types validate and format; they never rewrite stored values (contract 4)."""

from __future__ import annotations

import copy
import re

import pytest
from test_run_templates_contract_doc import BLOCKS, FIELD_TYPES, TEXT

from expnote import run_templates
from expnote.run_templates import fields as ft
from expnote.run_templates import resolve


def fmt(type_id, value, lang="en", **extra):
    return ft.format_value(value, {"key": "k", "type": type_id, **extra}, lang)


def check(type_id, value, **extra):
    return ft.validate_value(value, {"key": "k", "type": type_id, **extra})


def test_registry_has_every_type_the_contract_lists():
    assert {f.id for f in ft.field_types()} == FIELD_TYPES
    assert [f.id for f in ft.field_types()] == sorted(f.id for f in ft.field_types())


def test_registry_rejects_duplicates_and_bad_ids():
    with pytest.raises(ValueError, match="already registered"):
        ft.register_field_type(ft.get_field_type("text"))
    with pytest.raises(ValueError, match="invalid"):
        ft.register_field_type(
            ft.FieldType("Bad_Id", lambda v, d: [], lambda v, d, lang: "")
        )


def test_third_parties_can_register_a_type():
    custom = ft.FieldType("acme-colour", lambda v, d: [], lambda v, d, lang: f"<{v}>")
    ft.register_field_type(custom)
    try:
        assert fmt("acme-colour", "red") == "<red>"
        assert ft.is_field_type("acme-colour")
    finally:
        del ft._REGISTRY["acme-colour"]


def test_unknown_type_is_json_and_a_template_problem():
    assert ft.get_field_type("mystery").id == "json"
    assert not ft.is_field_type("mystery")
    assert fmt("mystery", {"b": 1, "a": "é"}) == '{"a": "é", "b": 1}'


@pytest.mark.parametrize(
    ("type_id", "good", "bad"),
    [
        ("scalar", ["1", 1, True, 2.5], []),
        ("text", ["a"], [1, None, ["a"]]),
        ("longtext", ["a\nb"], [1]),
        ("int", [3, "3", " 7 ", 3.0, "3.0"], [3.5, "x", True, "", None]),
        ("float", [3, 3.5, "3.5", "1e3"], ["x", True, float("nan"), None]),
        ("bool", [True, False], ["true", 1, None]),
        (
            "date",
            ["2026-03-04", "2026-03-04T10:00:00Z", "2026-03-04T10:00:00+08:00"],
            ["04/03/2026", "x", 5],
        ),
        (
            "url",
            ["https://a.example/x", "HTTP://a.example"],
            ["javascript:alert(1)", "ftp://x", "a.example", 5],
        ),
        ("path", ["/a/b", "rel/x"], [1]),
        (
            "qty",
            [{"value": 2, "unit": "kg"}, {"value": 0.5, "unit": ""}],
            [1, {"value": "2", "unit": "kg"}, {"value": 2}, {"unit": "kg"}],
        ),
        (
            "ratio",
            [
                {"k": 0, "n": 0},
                {"k": 14, "n": 20},
                {"k": 3, "n": 4, "ci_level": 0.9, "ci_method": "wilson"},
            ],
            [
                {"k": 5, "n": 4},
                {"k": -1, "n": 4},
                {"k": 1.5, "n": 4},
                [1, 2],
                {"k": 1, "n": 4, "ci_level": 0.8},
                {"k": 1, "n": 4, "ci_method": "exact"},
            ],
        ),
        (
            "ref-rig",
            [{"id": "rig-a", "rev": 3}],
            ["rig-a", {"id": "rig-a"}, {"id": "", "rev": 1}, {"id": "a", "rev": 0}],
        ),
        ("ref-run", ["run-a", "[[run-a]]"], ["", "[[]]", 5, None]),
        ("json", [None, 1, {"a": [1]}], []),
    ],
)
def test_validate_accepts_and_rejects(type_id, good, bad):
    for value in good:
        assert check(type_id, value) == [], (type_id, value)
    for value in bad:
        assert check(type_id, value), (type_id, value)


def test_enum_checks_values_and_labels_them():
    fd = {"values": ["ok", {"id": "drift", "label": ["Drift", "漂移"]}]}
    assert check("enum", "ok", **fd) == [] and check("enum", "drift", **fd) == []
    assert "must be one of: ok, drift" in check("enum", "late", **fd)[0]
    assert check("enum", 3, **fd)
    assert fmt("enum", "drift", **fd) == "Drift"
    assert fmt("enum", "drift", "zh", **fd) == "漂移"
    assert fmt("enum", "late", **fd) == "late"  # unknown values are still shown


def test_list_kv_and_table_validate_their_cells():
    assert check("list", [1, 2], item="int") == []
    assert check("list", [1, "x"], item="int") == ["[1]: must be a whole number"]
    assert check("list", "x", item="int") == ["must be a list"]
    cols = [{"key": "n", "type": "int", "label": "N"}, {"key": "u", "type": "text"}]
    assert check("kv", {"n": 1, "u": "a", "extra": [1]}, columns=cols) == []
    assert check("kv", {"n": "x"}, columns=cols) == ["n: must be a whole number"]
    assert check("kv", [], columns=cols) == ["must be an object"]
    assert check("table", [{"n": 1}, {"n": "x"}, 5], columns=cols) == [
        "row 2: n: must be a whole number", "row 3: must be an object"
    ]  # fmt: skip
    assert check("table", {}, columns=cols) == ["must be a list of rows"]


def test_numeric_strings_are_accepted_and_shown_as_numbers_never_rewritten():
    metadata = {"n": "3.50", "m": "007"}
    before = copy.deepcopy(metadata)
    assert check("float", metadata["n"]) == [] and check("int", metadata["m"]) == []
    assert fmt("float", metadata["n"]) == "3.5" and fmt("int", metadata["m"]) == "7"
    assert (
        fmt("float", 3.0) == "3"
        and fmt("float", 0.1) == "0.1"
        and fmt("int", 12) == "12"
    )
    assert (
        fmt("float", 2.5, unit="mm") == "2.5 mm" and fmt("text", "t", unit="mm") == "t"
    )
    assert metadata == before
    assert fmt("float", "x") == "x"  # bad values are shown, not hidden


def test_text_formats():
    assert fmt("qty", {"value": 2, "unit": "kg"}) == "2 kg"
    assert fmt("qty", {"value": 2.50, "unit": ""}) == "2.5"
    assert fmt("bool", True) == "yes" and fmt("bool", False, "zh") == "否"
    assert fmt("bool", True, "mixed") == "yes"
    assert fmt("ref-rig", {"id": "rig-a", "rev": 3}) == "rig-a@3"
    assert fmt("ref-run", "[[run-a]]") == "run-a"
    assert fmt("list", ["a", "b"], item="text") == "a, b"
    assert fmt("scalar", True) == "true" and fmt("scalar", 1) == "1"
    assert fmt("date", "2026-03-04") == "2026-03-04"
    cols = [
        {
            "key": "trans_mm",
            "type": "float",
            "label": ["Translation", "平移"],
            "unit": "mm",
        },
        {"key": "note", "type": "text", "label": "Note"},
    ]
    assert fmt("kv", {"note": "n", "trans_mm": 1.5, "zz": 2}, columns=cols) == (
        "Translation: 1.5 mm; Note: n; zz: 2"
    )  # fmt: skip
    assert fmt("kv", {"trans_mm": 1.5}, "zh", columns=cols) == "平移: 1.5 mm"
    rows = [{"note": "a"}, {"note": "b", "trans_mm": 2}]
    assert fmt("table", rows, columns=cols) == "Note: a\nTranslation: 2 mm, Note: b"
    assert fmt("kv", "oops", columns=cols) == "oops"  # formatting never raises


def test_resolve_label_shapes():
    assert ft.resolve_label("x") == "x" and ft.resolve_label(None) == ""
    assert (
        ft.resolve_label(["a", "b"], "en") == "a"
        and ft.resolve_label(["a", "b"], "zh") == "b"
    )
    assert (
        ft.resolve_label(["a"], "zh") == "a"
        and ft.resolve_label(["a", "b"], "mixed") == "a"
    )
    both = {"en": "E", "zh": "Z", "mixed": "M"}
    assert [ft.resolve_label(both, lang) for lang in ("en", "zh", "mixed")] == [
        "E",
        "Z",
        "M",
    ]
    assert ft.resolve_label({"en": "E", "zh": "Z"}, "mixed") == "E"
    assert ft.resolve_label({"zh": "Z"}, "en") == "Z"
    assert ft.resolve_label("@runs.run.purpose") == "@runs.run.purpose"


# ---- ratio and Wilson (contract 4.1) ----


def doc_reference_rows():
    section = TEXT[TEXT.index("Reference values") :]
    return re.findall(r"^\| (\d+)/(\d+) \| ([\d.]+)–([\d.]+) \|$", section, re.M)


def test_ratio_text_matches_the_contract_reference_values():
    rows = doc_reference_rows()
    assert len(rows) >= 6
    for k, n, lo, hi in rows:
        want = f"{k}/{n} = {100 * int(k) / int(n):.1f}% (Wilson 95% CI {lo}–{hi}%)"
        assert fmt("ratio", {"k": int(k), "n": int(n)}) == want


def test_ratio_edges():
    assert fmt("ratio", {"k": 0, "n": 0}) == "0/0"
    assert fmt("ratio", {"k": 14, "n": 20, "ci_level": 0.9}).startswith(
        "14/20 = 70.0% (Wilson 90% CI"
    )
    assert "Wilson 99% CI" in fmt("ratio", {"k": 14, "n": 20, "ci_level": 0.99})
    assert fmt("ratio", {"k": 3, "n": 4, "ci_method": "clopper-pearson"}) == "3/4"
    assert fmt("ratio", {"k": 5, "n": 4}) == '{"k": 5, "n": 4}'
    low, high = ft.wilson_interval(0, 10)
    assert (round(100 * low, 1), round(100 * high, 1)) == (0.0, 27.8)
    low, high = ft.wilson_interval(10, 10)
    assert (round(100 * low, 1), round(100 * high, 1)) == (72.2, 100.0)


# ---- validate_metadata ----


def resolved(template_id):
    return resolve.load_catalog(None).entries[template_id].resolved


@pytest.fixture
def doc_builtins(tmp_path, monkeypatch):
    import json

    for name, block in BLOCKS.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(block), encoding="utf-8")
    monkeypatch.setattr(resolve, "BUILTIN_DIR", tmp_path)


def test_ml_rl_never_warns():
    assert (
        run_templates.validate_metadata(resolved("ml-rl"), {"seed": [1], "x": object()})
        == []
    )


def test_robotics_metadata_warnings(doc_builtins):
    tpl = resolved("robotics-policy-eval")
    metadata = {
        "robotics.success": {"k": 5, "n": 4},
        "robotics.git_dirty": "no",
        "robotics.seeds": [1, "x"],
        "robotics.step_response": {"overshoot_pct": "high"},
        "seed": "1",  # a legacy key outside the namespace is not checked
        "robotics.n_trials_planned": None,  # null counts as missing
    }
    problems = run_templates.validate_metadata(tpl, metadata)
    assert "robotics.success: k must not exceed n" in problems
    assert "robotics.git_dirty: must be true or false" in problems
    assert "robotics.seeds: [1]: must be a whole number" in problems
    assert "robotics.step_response: overshoot_pct: must be a number" in problems
    assert "robotics.step_response: also needs robotics.definitions" in problems
    assert "robotics.rig: required field is missing" in problems
    assert "robotics.n_trials_planned: required field is missing" in problems
    assert not any(p.startswith("seed") for p in problems)
    assert problems == run_templates.validate_metadata(tpl, metadata)  # deterministic


def test_a_complete_record_has_no_warnings(doc_builtins):
    tpl = resolved("robotics-field-trial")
    metadata = {
        "robotics.rig": {"id": "rig-a", "rev": 1},
        "robotics.route": {"map_id": "m1", "length": {"value": 40, "unit": "m"}},
        "robotics.environment": [{"key": "light", "value": "dusk"}],
        "robotics.success": {"k": 14, "n": 20},
        "robotics.navigation": {"spl": 0.8},
        "robotics.incidents": [{"time": "10:00", "type": "estop", "severity": "low"}],
    }
    assert run_templates.validate_metadata(tpl, metadata) == []

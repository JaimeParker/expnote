"""Template schema v1: what loads, what is rejected, what only warns (contract 3)."""

from __future__ import annotations

import copy

import pytest
from test_run_templates_contract_doc import BLOCKS

from expnote.run_templates import resolve
from expnote.run_templates.schema import (
    TemplateError,
    semantic_problems,
    validate_merged,
    validate_raw,
)

BASE = {
    "kind": "expnote-run-template",
    "schema_version": 1,
    "id": "mine",
    "version": 1,
    "label": "Mine",
    "sections": [
        {"id": "purpose", "component": "text", "options": {"field": "purpose"}}
    ],
}


def doc(**changes):
    out = copy.deepcopy(BASE)
    out.update(changes)
    return out


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_every_contract_example_is_a_valid_raw_document(name):
    assert validate_raw(BLOCKS[name], name) == []


def test_a_minimal_document_is_valid():
    assert validate_raw(doc(), "mine") == []


def test_unknown_top_level_keys_are_rejected_but_x_keys_are_ignored():
    assert "unknown key 'colour'" in validate_raw(doc(colour="red"))
    assert validate_raw(doc(**{"x-acme": {"anything": 1}})) == []


@pytest.mark.parametrize("key", ["compare", "adapters", "field_types"])
def test_reserved_keys_must_be_null(key):
    assert validate_raw(doc(**{key: None})) == []
    assert any(key in e for e in validate_raw(doc(**{key: {}})))


@pytest.mark.parametrize(
    ("changes", "needle"),
    [
        ({"kind": "other"}, "kind"),
        ({"schema_version": 2}, "schema_version"),
        ({"schema_version": True}, "schema_version"),
        ({"id": "Bad Id"}, "id must match"),
        ({"version": 0}, "version"),
        ({"version": "1"}, "version"),
        ({"label": 3}, "label"),
        ({"label": ["a", "b", "c"]}, "label"),
        ({"label": {"fr": "x"}}, "label"),
        ({"extends": "Bad"}, "extends"),
        ({"abstract": "yes"}, "abstract"),
        ({"validation": "strict"}, "validation"),
        ({"namespace": "Bad.Ns"}, "namespace"),
        ({"labels": {"colour": "x"}}, "not a base field"),
        ({"hide": ["colour"]}, "not a base field"),
        ({"statuses": [{"id": "a", "tone": "loud"}]}, "tone"),
        ({"statuses": [{"id": "a"}, {"id": "a"}]}, "duplicate status"),
        ({"benchmark": {"row_label": "x"}}, "col_label"),
        (
            {"list": {"columns": [{"id": "r", "source": "nope", "label": "R"}]}},
            "source",
        ),
        (
            {
                "list": {
                    "columns": [
                        {"id": "r", "source": "id", "label": "R", "col": "wide"}
                    ]
                }
            },
            "col",
        ),
        ({"sections": [{"id": "a"}]}, "component is required"),
        ({"sections": [{"id": "A", "component": "text"}]}, "not a valid id"),
        ({"sections": [{"id": "a", "component": "text", "region": "side"}]}, "region"),
        (
            {"sections": [{"id": "a", "component": "text", "when": {"colour": "x"}}]},
            "predicate",
        ),
        (
            {"sections": [{"id": "a", "component": "text", "when": {"any": []}}]},
            "non-empty",
        ),
        (
            {"sections": [{"id": "a", "component": "text", "edit": {"cols": 3}}]},
            "unknown key",
        ),
        (
            {"sections": [{"id": "a", "component": "text", "colour": 1}]},
            "unknown key 'colour'",
        ),
        ({"fields": [{"key": "Bad", "type": "text"}]}, "valid key"),
        ({"fields": [{"key": "status", "type": "text"}]}, "base field name"),
        (
            {"fields": [{"key": "a", "type": "text"}, {"key": "a", "type": "int"}]},
            "duplicate",
        ),
        ({"fields": [{"key": "a", "type": "text", "colour": 1}]}, "unknown key"),
        ({"fields": [{"key": "a", "type": "enum", "values": []}]}, "values"),
        (
            {"fields": [{"key": "a", "type": "table", "columns": [{"key": "A.b"}]}]},
            "valid key",
        ),
        ({"rig": {"colour": 1}}, "unknown key"),
    ],
)
def test_structural_errors_name_the_problem(changes, needle):
    errors = validate_raw(doc(**changes), "mine")
    assert any(needle in e for e in errors), errors


def test_id_must_equal_the_file_stem():
    assert any("must equal the file name" in e for e in validate_raw(doc(), "other"))


def test_not_an_object_is_one_error():
    assert validate_raw([], None) == ["template must be a JSON object"]


def merged(**changes):
    return resolve.merge(doc(**changes), None)


def test_a_child_preset_may_leave_out_what_it_inherits():
    child = {
        **BASE,
        "extends": "robotics",
        "fields": [{"key": "robotics.rig", "required": True}],
    }
    assert validate_raw(child) == []
    assert any(
        "type is required" in e for e in validate_merged(merged(fields=[{"key": "a"}]))
    )


def test_merged_fields_must_be_complete_and_inside_the_namespace():
    errors = validate_merged(
        merged(
            namespace="lab",
            fields=[
                {"key": "other.x", "type": "text"},
                {"key": "lab.e", "type": "enum"},
                {"key": "lab.t", "type": "table"},
                {"key": "lab.l", "type": "list"},
                {"key": "lab.k", "type": "kv", "columns": [{"key": "a"}]},
            ],
        )
    )
    text = "; ".join(errors)
    for needle in ("start with 'lab.'", "enum needs values", "table needs columns",
                   "list needs item", "column 'a' needs a type"):  # fmt: skip
        assert needle in text, text


def test_merged_sections_need_unique_ids_and_a_section_unless_abstract():
    both = merged(sections=[BASE["sections"][0], BASE["sections"][0]])
    assert any("duplicate section id" in e for e in validate_merged(both))
    assert any(
        "at least one section" in e for e in validate_merged(merged(sections=[]))
    )
    assert validate_merged(merged(sections=[], abstract=True)) == []


def test_use_without_a_parent_is_an_error():
    with pytest.raises(TemplateError, match="use"):
        merged(sections=[{"use": "purpose"}])


def test_contract_examples_have_no_semantic_problems(tmp_path, monkeypatch):
    for name, block in BLOCKS.items():
        (tmp_path / f"{name}.json").write_text(__import__("json").dumps(block))
    monkeypatch.setattr(resolve, "BUILTIN_DIR", tmp_path)
    catalog = resolve.load_catalog(None)
    assert catalog.errors == []
    for entry in catalog.entries.values():
        assert entry.problems == [], (entry.id, entry.problems)


def test_semantic_problems_never_block_loading_but_name_the_reference():
    resolved = resolve.normalize(
        merged(
            fields=[
                {"key": "a", "type": "mystery"},
                {"key": "l", "type": "list", "item": "mystery"},
                {
                    "key": "k",
                    "type": "kv",
                    "columns": [{"key": "c", "type": "mystery"}],
                },
                {"key": "r", "type": "text", "requires": ["ghost"]},
            ],
            list={"columns": [{"id": "r", "source": "metadata:ghost", "label": "R"}]},
            sections=[
                {
                    "id": "a",
                    "component": "kv",
                    "options": {"fields": ["ghost"]},
                    "when": {"present": "ghost"},
                },
                {"id": "b", "component": "text", "options": {"field": "ghost"}},
                {"id": "c", "component": "table", "options": {"field": "ghost"}},
                {
                    "id": "d",
                    "component": "text",
                    "editable": True,
                    "options": {"field": "status"},
                },
            ],
        )
    )
    text = "\n".join(semantic_problems(resolved))
    for needle in ("unknown type 'mystery'", "unknown item type", "column 'c'",
                   "requires undeclared field 'ghost'", "list column 'r'",
                   "section 'a': undeclared field 'ghost'", "when uses undeclared",
                   "section 'b': 'ghost' is not a base field",
                   "section 'c': undeclared field", "only purpose"):  # fmt: skip
        assert needle in text, (needle, text)

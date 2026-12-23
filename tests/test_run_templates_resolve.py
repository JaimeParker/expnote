"""Layered resolution and the `extends`/`use` merge rules (contract 3.2, 3.3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_run_templates_contract_doc import BLOCKS, COMPONENTS, FIELD_TYPES, _merge

from expnote import run_templates
from expnote.run_templates import resolve
from expnote.workspace import config_home

MINIMAL_SECTION = {
    "id": "purpose",
    "component": "text",
    "options": {"field": "purpose"},
}


def template(template_id: str, **changes) -> dict:
    out = {
        "kind": "expnote-run-template",
        "schema_version": 1,
        "id": template_id,
        "version": 1,
        "label": template_id,
        "sections": [MINIMAL_SECTION],
    }
    out.update(changes)
    return out


def put(directory: Path, doc: dict, name: str | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name or doc['id']}.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


@pytest.fixture
def builtin(tmp_path, monkeypatch) -> Path:
    """A built-in layer made of the contract's examples (independent of data/)."""
    directory = tmp_path / "builtin"
    for block in BLOCKS.values():
        put(directory, block)
    monkeypatch.setattr(resolve, "BUILTIN_DIR", directory)
    return directory


@pytest.fixture
def user_dir() -> Path:
    return config_home() / "run-templates"


@pytest.fixture
def project_dir(tmp_path) -> Path:
    return tmp_path / "workspace"


def entry(template_id, project_dir=None):
    return resolve.load_catalog(project_dir).entries[template_id]


def test_packaged_ml_rl_is_the_contract_block():
    path = Path(resolve.__file__).parent / "data" / "ml-rl.json"
    assert json.loads(path.read_text(encoding="utf-8")) == BLOCKS["ml-rl"]
    catalog = resolve.load_catalog(None)
    assert catalog.entries["ml-rl"].source == "builtin"
    assert catalog.entries["ml-rl"].problems == []
    assert run_templates.resolve_template(None, None)["id"] == "ml-rl"
    assert run_templates.resolve_template("", None)["id"] == "ml-rl"


def test_ml_rl_resolves_to_todays_page_and_list():
    resolved = run_templates.resolve_template("ml-rl", None)
    assert [s["id"] for s in resolved["sections"]] == [
        "purpose", "relation", "result", "metadata", "wandb", "tensorboard",
        "analysis", "docs",
    ]  # fmt: skip
    assert [c["id"] for c in resolved["list"]["columns"]] == [
        "run", "status", "purpose", "relation", "result"
    ]  # fmt: skip
    assert resolved["statuses"] is None and resolved["validation"] == "off"
    assert resolved["namespace"] is None and resolved["benchmark"] is None
    assert [s["title"] for s in resolved["sections"] if s["component"] == "text"] == [
        "@runs.run.purpose", "@runs.run.relation", "@runs.run.result",
    ]  # fmt: skip
    assert [c["col"] for c in resolved["list"]["columns"]] == [
        "id", "fit", "text", "text", "text"
    ]  # fmt: skip
    rows = {s["id"]: s.get("edit", {}).get("rows") for s in resolved["sections"]}
    assert (rows["purpose"], rows["relation"], rows["result"], rows["analysis"]) == (
        4, 4, 3, 12,
    )  # fmt: skip
    panels = {s["id"]: s for s in resolved["sections"] if s["component"] == "metrics"}
    assert panels["wandb"]["dom_id"] == "wandb-panel"
    assert panels["tensorboard"]["dom_id"] == "tensorboard-panel"
    assert panels["wandb"]["when"] == {"present": "wandb_url"}
    assert "abstract" not in resolved and "extends" not in resolved


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_each_contract_example_resolves_like_the_reference_merge(builtin, name):
    reference = _merge(BLOCKS[name], BLOCKS)
    got = entry(name)
    assert got.problems == [] and got.source == "builtin" and got.shadows is None
    for key in ("id", "version", "label", "namespace", "validation", "statuses",
                "fields", "sections", "benchmark"):  # fmt: skip
        assert got.resolved[key] == reference.get(key), key
    assert got.resolved["labels"] == reference.get("labels", {})
    assert got.resolved["hide"] == reference.get("hide", [])
    assert got.resolved["rig"]["fields"] == reference.get("rig", {}).get("fields", [])
    assert got.abstract is (name == "robotics")
    assert got.extends == BLOCKS[name].get("extends")
    for section in got.resolved["sections"]:
        assert section["component"] in COMPONENTS, (name, section["id"])
        for column in section.get("options", {}).get("columns", []):
            assert column["type"] in FIELD_TYPES, (name, section["id"], column)


def test_presets_expand_use_entries_and_keep_parent_options(builtin):
    resolved = entry("robotics-control-tuning").resolved
    media = next(s for s in resolved["sections"] if s["id"] == "media")
    assert media["options"] == {
        "artifact_kinds": ["plot", "image", "video"],
        "layout": "grid",
    }
    assert all("use" not in s for s in resolved["sections"])
    assert [s["id"] for s in resolved["sections"]][:4] == [
        "purpose", "relation", "result", "platform"
    ]  # fmt: skip
    field = next(f for f in resolved["fields"] if f["key"] == "robotics.controller")
    assert field["required"] is True and field["type"] == "kv"
    assert resolved["labels"] == {"purpose": ["Question", "研究问题"]}
    assert "use" not in json.dumps(resolved["sections"])


def test_precedence_project_over_user_over_builtin(builtin, user_dir, project_dir):
    assert entry("ml-rl", project_dir).source == "builtin"
    put(user_dir, template("ml-rl", label="User"))
    got = entry("ml-rl", project_dir)
    assert (got.source, got.shadows, got.resolved["label"]) == (
        "user",
        "builtin",
        "User",
    )
    put(project_dir / "run-templates", template("ml-rl", label="Project"))
    got = entry("ml-rl", project_dir)
    assert (got.source, got.shadows, got.resolved["label"]) == (
        "project", "user", "Project",
    )  # fmt: skip
    assert entry("ml-rl", None).source == "user"  # no workspace, no project layer


def test_files_are_read_at_call_time(builtin, project_dir):
    path = put(project_dir / "run-templates", template("mine", label="One"))
    assert run_templates.resolve_template("mine", project_dir)["label"] == "One"
    path.write_text(json.dumps(template("mine", label="Two")), encoding="utf-8")
    assert run_templates.resolve_template("mine", project_dir)["label"] == "Two"
    path.unlink()
    with pytest.raises(run_templates.TemplateNotFound, match="unknown template 'mine'"):
        run_templates.resolve_template("mine", project_dir)


def test_a_broken_file_is_listed_and_skipped_and_the_next_layer_wins(
    builtin, user_dir, project_dir
):
    directory = project_dir / "run-templates"
    directory.mkdir(parents=True)
    (directory / "ml-rl.json").write_text("{not json", encoding="utf-8")
    put(directory, template("mine", colour="red"))
    put(directory, template("other"), name="not-matching")
    (directory / "notes.txt").write_text("ignored", encoding="utf-8")
    (directory / ".hidden.json").write_text("{", encoding="utf-8")
    catalog = resolve.load_catalog(project_dir)
    assert catalog.entries["ml-rl"].source == "builtin"
    assert "mine" not in catalog.entries
    errors = {(e["id"], e["source"]): e["message"] for e in catalog.errors}
    assert errors[("ml-rl", "project")] == "not valid UTF-8 JSON"
    assert "unknown key 'colour'" in errors[("mine", "project")]
    assert "must equal the file name" in errors[("not-matching", "project")]
    assert not any(e["id"].startswith(".") for e in catalog.errors)
    assert catalog.errors == sorted(
        catalog.errors, key=lambda e: (e["id"], e["source"], e["message"])
    )
    assert all(str(project_dir) not in e["message"] for e in catalog.errors)


def test_a_broken_override_falls_back_to_the_shadowed_layer(builtin, user_dir):
    put(user_dir, template("ml-rl", extends="ghost"))
    catalog = resolve.load_catalog(None)
    assert catalog.entries["ml-rl"].source == "builtin"
    assert any(e["id"] == "ml-rl" and "unknown template 'ghost'" in e["message"]
               for e in catalog.errors)  # fmt: skip


def test_extends_cycle_is_an_error_for_those_templates_only(builtin, user_dir):
    put(user_dir, template("a", extends="b"))
    put(user_dir, template("b", extends="a"))
    put(user_dir, template("fine", extends="ml-rl"))
    catalog = resolve.load_catalog(None)
    assert "a" not in catalog.entries and "b" not in catalog.entries
    assert "fine" in catalog.entries and "ml-rl" in catalog.entries
    messages = {e["id"]: e["message"] for e in catalog.errors}
    assert "extends cycle: a -> b -> a" in messages["a"]
    assert "cycle" in messages["b"]


def test_extends_depth_limit(builtin, user_dir):
    for index in range(10):
        parent = None if index == 0 else f"t{index - 1}"
        put(user_dir, template(f"t{index}", extends=parent))
    catalog = resolve.load_catalog(None)
    assert "t7" in catalog.entries
    assert "t9" not in catalog.entries
    assert any(
        "deeper than 8" in e["message"] for e in catalog.errors if e["id"] == "t9"
    )


def test_parent_is_looked_up_in_the_childs_layer_or_lower_only(
    builtin, user_dir, project_dir
):
    put(project_dir / "run-templates", template("proj-base"))
    put(user_dir, template("child", extends="proj-base"))  # user cannot extend project
    put(
        builtin, template("core-child", extends="user-base")
    )  # built-in cannot extend user
    put(user_dir, template("user-base"))
    catalog = resolve.load_catalog(project_dir)
    assert "child" not in catalog.entries and "core-child" not in catalog.entries
    messages = {e["id"]: e["message"] for e in catalog.errors}
    assert "unknown template 'proj-base'" in messages["child"]
    assert "unknown template 'user-base'" in messages["core-child"]


def test_a_shadow_may_extend_the_template_it_shadows(builtin, project_dir):
    put(
        project_dir / "run-templates",
        template(
            "ml-rl",
            extends="ml-rl",
            label="Mine",
            hide=["relation"],
            sections=[{"use": "purpose"}],
        ),
    )
    got = entry("ml-rl", project_dir)
    assert (got.source, got.shadows, got.extends) == ("project", "builtin", "ml-rl")
    assert got.resolved["label"] == "Mine" and got.resolved["hide"] == ["relation"]
    assert [s["id"] for s in got.resolved["sections"]] == ["purpose"]
    assert [f["key"] for f in got.resolved["fields"]][0] == "algo"  # inherited


def test_a_child_of_a_shadowed_template_sees_the_users_version(
    builtin, user_dir, project_dir
):
    put(user_dir, template("ml-rl", label="User ml-rl"))
    put(project_dir / "run-templates", template("kid", extends="ml-rl"))
    assert entry("kid", project_dir).resolved["sections"] == [MINIMAL_SECTION]


def test_merge_rules(builtin, user_dir):
    parent = template(
        "p",
        abstract=True,
        namespace="lab",
        validation="warn",
        labels={"purpose": "P", "result": "R"},
        hide=["relation"],
        statuses=[{"id": "a"}],
        fields=[
            {"key": "lab.x", "type": "text", "label": "X"},
            {"key": "lab.y", "type": "int", "label": "Y"},
        ],
        list={"columns": [{"id": "run", "source": "id", "label": "Run"}]},
        benchmark={"row_label": "r", "col_label": "c"},
        sections=[
            MINIMAL_SECTION,
            {
                "id": "kv",
                "component": "kv",
                "title": "T",
                "options": {"fields": ["lab.x"], "keep": 1},
            },
            {"id": "gone", "component": "text", "options": {"field": "result"}},
        ],
        rig={"fields": [{"key": "a", "type": "text"}, {"key": "b", "type": "text"}]},
        **{"x-acme": 1},
    )
    child = template(
        "c",
        extends="p",
        label="Child",
        version=3,
        description="d",
        labels={"result": "R2", "analysis": "A"},
        hide=["status"],
        statuses=[{"id": "b", "tone": "ok"}],
        fields=[
            {"key": "lab.y", "required": True},
            {"key": "lab.z", "type": "bool"},
        ],
        sections=[
            {"use": "kv", "title": "T2", "options": {"fields": ["lab.y"]}},
            {"use": "purpose"},
            {"id": "extra", "component": "docs", "region": "after"},
        ],
        rig={"fields": [{"key": "b", "label": "B"}, {"key": "c", "type": "text"}]},
    )
    put(user_dir, parent)
    put(user_dir, child)
    got = entry("c").resolved
    assert got["label"] == "Child" and got["version"] == 3 and got["description"] == "d"
    assert got["namespace"] == "lab" and got["validation"] == "warn"
    assert entry("c").abstract is False and entry("p").abstract is True
    assert got["labels"] == {"analysis": "A", "purpose": "P", "result": "R2"}
    assert got["hide"] == ["relation", "status"]
    assert got["statuses"] == [{"id": "b", "tone": "ok"}]
    assert got["fields"] == [
        {"key": "lab.x", "type": "text", "label": "X"},
        {"key": "lab.y", "type": "int", "label": "Y", "required": True},
        {"key": "lab.z", "type": "bool"},
    ]
    assert [s["id"] for s in got["sections"]] == ["kv", "purpose", "extra"]
    kv = got["sections"][0]
    assert kv["title"] == "T2" and kv["component"] == "kv"
    assert kv["options"] == {"fields": ["lab.y"], "keep": 1}  # merged one level
    assert got["list"] == parent["list"] and got["benchmark"] == parent["benchmark"]
    assert got["rig"]["fields"] == [
        {"key": "a", "type": "text"},
        {"key": "b", "type": "text", "label": "B"},
        {"key": "c", "type": "text"},
    ]
    assert got["x-acme"] == 1
    assert entry("p").resolved["sections"][2]["id"] == "gone"


def test_child_without_sections_inherits_and_empty_list_columns_replace(
    builtin, user_dir
):
    kid = template("kid", extends="ml-rl", list={"columns": [
        {"id": "run", "source": "id", "label": "Run", "col": "id"}]})  # fmt: skip
    del kid["sections"]
    put(user_dir, kid)
    got = entry("kid").resolved
    assert [s["id"] for s in got["sections"]][:3] == ["purpose", "relation", "result"]
    assert [c["id"] for c in got["list"]["columns"]] == ["run"]
    assert got["statuses"] is None


def test_use_of_an_unknown_parent_section_is_an_error(builtin, user_dir):
    put(user_dir, template("kid", extends="ml-rl", sections=[{"use": "ghost"}]))
    catalog = resolve.load_catalog(None)
    assert "kid" not in catalog.entries
    assert any("use 'ghost'" in e["message"] for e in catalog.errors)


def test_use_in_a_template_without_extends_is_an_error(builtin, user_dir):
    put(user_dir, template("kid", sections=[{"use": "purpose"}]))
    assert "kid" not in resolve.load_catalog(None).entries


def test_catalog_is_deterministic_and_sorted(builtin, user_dir):
    put(user_dir, template("zeta"))
    put(user_dir, template("alpha"))
    first = [e.listing() for e in resolve.load_catalog(None).sorted_entries()]
    second = [e.listing() for e in resolve.load_catalog(None).sorted_entries()]
    assert first == second
    ids = [e["id"] for e in first]
    assert ids == sorted(ids) and {"alpha", "zeta", "ml-rl", "robotics"} <= set(ids)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_a_missing_list_gets_the_default_columns(builtin, user_dir):
    put(user_dir, template("plain"))
    columns = entry("plain").resolved["list"]["columns"]
    assert [c["id"] for c in columns] == [
        "run",
        "status",
        "purpose",
        "relation",
        "result",
    ]


def test_candidate_documents_resolve_against_the_catalog(builtin, project_dir):
    good, problems = resolve.catalog_with_candidate(
        project_dir, template("cand", extends="robotics-policy-eval")
    )
    assert (
        problems == [] and good is not None and good.resolved["namespace"] == "robotics"
    )
    _, problems = resolve.catalog_with_candidate(
        project_dir, template("cand", colour=1)
    )
    assert problems == ["unknown key 'colour'"]
    _, problems = resolve.catalog_with_candidate(
        project_dir, template("cand", extends="ghost")
    )
    assert problems == ["extends unknown template 'ghost'"]
    again, problems = resolve.catalog_with_candidate(
        project_dir, template("ml-rl", extends="ml-rl")
    )
    assert (
        problems == []
        and again is not None
        and again.resolved["fields"][0]["key"] == "algo"
    )


def test_unknown_template_message_lists_usable_ids(builtin):
    with pytest.raises(run_templates.TemplateNotFound) as exc:
        run_templates.resolve_template("ghost", None)
    assert "ml-rl" in str(exc.value) and "robotics-policy-eval" in str(exc.value)
    assert "robotics," not in str(exc.value).replace(
        "robotics-", ""
    )  # abstract is not offered


def test_default_list_columns_equal_the_ml_rl_list():
    from expnote.run_templates.schema import DEFAULT_LIST_COLUMNS

    assert DEFAULT_LIST_COLUMNS == BLOCKS["ml-rl"]["list"]["columns"]


def test_a_namespaced_child_of_an_unnamespaced_parent_keeps_inherited_fields(
    builtin, project_dir
):
    child = template(
        "sweep",
        extends="ml-rl",
        namespace="sweep",
        fields=[{"key": "sweep.lr", "type": "float", "label": "lr"}],
    )
    got, problems = resolve.catalog_with_candidate(project_dir, child)
    assert problems == [], problems
    assert got is not None and got.resolved["namespace"] == "sweep"
    keys = [f["key"] for f in got.resolved["fields"]]
    assert keys[:2] == ["algo", "env_id"] and keys[-1] == "sweep.lr"
    # an inherited field may be overridden without moving into the namespace
    tweak = template(
        "sweep2",
        extends="ml-rl",
        namespace="sweep",
        fields=[{"key": "seed", "required": True}],
    )
    _, problems = resolve.catalog_with_candidate(project_dir, tweak)
    assert problems == []


def test_a_template_must_namespace_the_new_fields_it_declares(builtin, project_dir):
    child = template(
        "sweep",
        extends="ml-rl",
        namespace="sweep",
        fields=[{"key": "lr", "type": "float", "label": "lr"}],
    )
    _, problems = resolve.catalog_with_candidate(project_dir, child)
    assert problems and "key must start with 'sweep.'" in problems[0]

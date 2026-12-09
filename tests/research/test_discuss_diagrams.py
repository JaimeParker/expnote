"""Topic-scoped Mermaid diagram storage, CLI, export and API contracts."""

import json

from fastapi.testclient import TestClient
from test_discussions import command
from typer.testing import CliRunner
from writekit import registered_vault

from expnote.cli import app
from expnote.research import annotation_store, discuss_web, discussions
from expnote.research.annotation_store import AnnotationStore
from expnote.research.registry import open_project
from expnote.research.storage_paths import document_dir
from expnote.research.web_routes import create_research_app
from expnote.research.writeback import project_state_dir

FLOW = "flowchart TD\n  A[Start] --> B[End]\n"


def invoke(*args, input=None):
    return CliRunner().invoke(app, [str(arg) for arg in args], input=input)


def result_data(result):
    assert result.stdout, result.output
    return json.loads(result.stdout)["data"]


def setup_topic(tmp_path):
    registered_vault(tmp_path)
    command("topic", "new", "20261207_flow", "--title", "Flow", "--apply")
    return open_project("mockid")


def test_v9_to_v10_migration_creates_diagram_table():
    with AnnotationStore.memory() as store:
        store.conn.execute("DROP TABLE discussion_diagrams")
        store.meta_set("schema_version", "9")
        annotation_store._migrate_v9_to_v10(store)
        assert store.meta_get("schema_version") == "10"
        columns = {
            row["name"]
            for row in store.conn.execute("PRAGMA table_info(discussion_diagrams)")
        }
        assert {
            "diagram_id", "topic_id", "slug", "title", "mermaid", "summary",
            "round_no", "version", "updated_by", "created_at", "updated_at",
            "archived_at",
        } <= columns


def test_diagram_cli_versions_sources_archives_and_exports(tmp_path):
    context = setup_topic(tmp_path)
    source_file = tmp_path / "flow.mmd"
    source_file.write_text(FLOW, encoding="utf-8")

    dry_run = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline",
        "--file", source_file, "--topic", "20261207_flow", "--json",
    )
    assert dry_run.exit_code == 4, dry_run.output
    assert result_data(dry_run)["dryRun"] is True
    with AnnotationStore.open("mockid") as store:
        assert discussions.diagram_list(store) == []

    created = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline",
        "--file", source_file, "--summary", "A tiny flow.", "--round", "1",
        "--topic", "20261207_flow", "--apply", "--json",
    )
    assert created.exit_code == 0, created.output
    first = result_data(created)["diagram"]
    assert first["diagram_id"] == "20261207_flow:pipeline"
    assert first["version"] == 1

    update_stdin = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline updated",
        "--stdin", "--topic", "20261207_flow", "--apply", "--json",
        input=FLOW + "%% stdin\n",
    )
    assert update_stdin.exit_code == 0, update_stdin.output
    assert result_data(update_stdin)["diagram"]["version"] == 2

    update_text = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline final",
        "--mermaid", FLOW, "--topic", "20261207_flow", "--apply", "--json",
    )
    assert update_text.exit_code == 0, update_text.output
    assert result_data(update_text)["diagram"]["version"] == 3

    shown = invoke("discuss", "diagram", "show", "pipeline", "--json")
    assert shown.exit_code == 0, shown.output
    assert result_data(shown)["diagram"]["title"] == "Pipeline final"
    listed = invoke("discuss", "diagram", "list", "--topic", "20261207_flow", "--json")
    assert [row["slug"] for row in result_data(listed)["diagrams"]] == ["pipeline"]

    archived = invoke(
        "discuss", "diagram", "archive", "pipeline", "--topic", "20261207_flow",
        "--apply", "--json",
    )
    assert archived.exit_code == 0, archived.output
    assert result_data(archived)["diagram"]["archived_at"]
    assert result_data(invoke("discuss", "diagram", "list", "--json"))["diagrams"] == []
    assert len(
        result_data(
            invoke("discuss", "diagram", "list", "--include-archived", "--json")
        )["diagrams"]
    ) == 1

    restored = invoke(
        "discuss", "diagram", "restore", "pipeline", "--topic", "20261207_flow",
        "--apply", "--json",
    )
    assert restored.exit_code == 0, restored.output
    assert result_data(restored)["diagram"]["archived_at"] is None

    with AnnotationStore.open("mockid") as store:
        events = [
            row for row in store.rows("annotation_events")
            if row["entity_type"] == "diagram"
        ]
        assert [row["action"] for row in events] == [
            "set", "set", "set", "archive", "restore",
        ]
        first_markdown = discussions.diagrams_markdown(store)
        second_markdown = discussions.diagrams_markdown(store)
        assert first_markdown == second_markdown

    export = (
        document_dir(context.resolved, context.profile, "discuss")
        / "_expnote/DIAGRAMS.md"
    )
    assert export.is_file()
    markdown = export.read_text(encoding="utf-8")
    assert "## Pipeline final" in markdown
    with AnnotationStore.open("mockid") as store:
        assert markdown == discussions.diagrams_markdown(store)
    audit = project_state_dir("mockid") / "events.jsonl"
    assert audit.is_file()
    assert '"op": "store-mutation"' in audit.read_text(encoding="utf-8")


def test_diagram_sources_require_exactly_one_and_export_external_root(tmp_path):
    context = setup_topic(tmp_path)
    external = tmp_path / "external-discussions"
    external.mkdir()
    command("root", "--set", str(external), "--move", "--apply")
    context = open_project("mockid")
    invalid = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline",
        "--topic", "20261207_flow", "--json",
    )
    assert invalid.exit_code != 0

    created = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline",
        "--mermaid", FLOW, "--topic", "20261207_flow", "--apply", "--json",
    )
    assert created.exit_code == 0, created.output
    external_export = external / "_expnote/DIAGRAMS.md"
    assert external_export.is_file()
    assert "20261207_flow:pipeline" not in external_export.read_text(encoding="utf-8")
    assert "Pipeline" in external_export.read_text(encoding="utf-8")
    vault_export = (
        document_dir(context.resolved, context.profile, "discuss")
        / "_expnote/DIAGRAMS.md"
    )
    assert vault_export == external_export


def test_round_payload_and_diagram_endpoint(tmp_path):
    setup_topic(tmp_path)
    created = invoke(
        "discuss", "diagram", "set", "pipeline", "--title", "Pipeline",
        "--mermaid", FLOW, "--topic", "20261207_flow", "--apply", "--json",
    )
    assert created.exit_code == 0, created.output
    context = open_project("mockid")
    with AnnotationStore.open("mockid") as store:
        payload = discuss_web.round_payload(store, context, "20261207_flow")
        assert [row["slug"] for row in payload["diagrams"]] == ["pipeline"]
        summary = discuss_web.round_summary_payload(store, context, "20261207_flow")
        assert "diagrams" not in summary

    response = TestClient(create_research_app()).get(
        "/api/research/projects/mockid/discussions/topics/20261207_flow/diagrams"
    )
    assert response.status_code == 200
    assert [row["slug"] for row in response.json()["data"]["diagrams"]] == ["pipeline"]


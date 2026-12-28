"""What the JSONL store backup carries, and what a restore of it leaves.

`discuss export-store` writes the old discussion tables only; the export
bundle (`methodology export`) is the complete backup. A JSONL restore into an
empty store brings back no `batch_instructions` and no `user_words`, so a
published batch without an instruction must read as history and ask for
nothing, and the restore warning names the bundle restore.

The store comes from the `rich` fixture of `test_methodology_export`; every
id and sentence here is invented placeholder text.
"""

from __future__ import annotations

import json

import pytest
import test_methodology_export as export_tests
from test_methodology_export import applied, m, scalar, second_project

from expnote.research import annotation_export
from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    INSTRUCTIONS_SINCE,
    TABLES,
    AnnotationStore,
)
from expnote.research.errors import ResearchError

rich = export_tests.rich

# Tables of a v14 store the JSONL does not carry, by what they hold.
USERS_WORDS_OR_DECISIONS = {
    "user_words",  # the user's quotes, dialog answers and page acts
    "batch_instructions",  # what the user asked the agent to do with a batch
    "decision_answers",
    "decision_options",
    "method_decisions",
    "ruling_texts",
    "rulings",
    "questions",
    "risks",
    "findings",
    "working_agreements",
    "links",
    "plan_links",  # the user's request for a plan and its words
    "plan_exemptions",  # a plan the user left out of the map
    "doc_supplements",  # the documents attached to a version (a bundle restores them)
    "doc_attachments",  # the files of a page (a bundle restores the rows)
    "writing_rules",  # the user's writing rules (a bundle restores them)
    "records",
    "record_events",
    "record_aliases",
    "source_refs",
    "adoptions",
    "archive_marks",
    "blueprint_versions",  # user-approved blueprint snapshots and proposals
    "blueprint_phases",
    "blueprint_parts",
    "blueprint_steps",
    "blueprint_step_phases",
    "blueprint_step_records",
    "blueprint_record_groups",
    "blueprint_record_titles",
    "blueprint_step_hints",
    "blueprint_comments",
}
DERIVED_OR_CONFIGURED = {
    "review_marks",  # derived from answers and edits
    "doc_texts",  # copies of document text (the bundle writes them as files)
    "batch_actions",  # seeded configuration
    "link_rules",  # seeded configuration
    "meta",  # settings and caches of the store
}


def test_every_table_the_jsonl_leaves_out_is_classified():
    with AnnotationStore.memory() as store:
        tables = {
            r[0]
            for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }
    left_out = tables - set(TABLES)
    assert left_out == USERS_WORDS_OR_DECISIONS | DERIVED_OR_CONFIGURED


def test_the_restore_warning_names_the_bundle_restore():
    (warning,) = annotation_export.restore_warnings()
    assert warning["code"] == "STORE_RESTORE_PARTIAL"
    for named in (
        "user_words",
        "batch instructions",
        "plan links",
        "document supplements",
        "close_words",
        "restore-export",
    ):
        assert named in warning["message"]
    assert warning["remediation"].startswith("expnote methodology restore-export")


def test_the_jsonl_round_trips_and_leaves_a_batch_without_instruction_as_history(rich):
    with AnnotationStore.open_for_preview("mockid") as store:
        data = annotation_export.export_bytes(store)
        batch = scalar(
            "SELECT batch_id FROM review_batches WHERE status='published' "
            "ORDER BY batch_id LIMIT 1"
        )
        assert store.conn.execute("SELECT count(*) FROM batch_instructions").fetchone()[
            0
        ]
        assert ms.instruction_row(store, batch) is not None
        published_at = store.conn.execute(
            "SELECT published_at FROM review_batches WHERE batch_id=?", (batch,)
        ).fetchone()[0]
    lines = [json.loads(line) for line in data.decode().splitlines()]
    assert {"batch_instructions", "user_words"}.isdisjoint(
        line["recordType"] for line in lines
    )
    for since in ("2000-01-01T00:00:00+00:00", published_at, None):
        with AnnotationStore.memory() as fresh:
            if since is not None:
                fresh.meta_set(INSTRUCTIONS_SINCE, since)
            annotation_export.restore_rows(fresh, annotation_export.parse_export(data))
            assert not fresh.conn.execute("SELECT 1 FROM user_words").fetchall()
            assert ms.instruction_row(fresh, batch) is None
            assert ms.batch_view(fresh, batch)["state"] == "history"
            assert not ms.uninstructed(fresh, fresh.get("review_batches", batch))
            with pytest.raises(ResearchError) as refused:
                ms.open_instruction(fresh, batch, "version")
            assert refused.value.code == "BATCH_HISTORICAL"
            for table in (
                "annotations",
                "annotation_replies",
                "review_batches",
                "discussion_docs",
            ):
                assert len(fresh.rows(table)) == len(
                    [line for line in lines if line["recordType"] == table]
                )
            assert annotation_export.export_bytes(fresh) == data


def test_a_mark_later_than_every_batch_is_left_alone(rich):
    with AnnotationStore.open_for_preview("mockid") as store:
        data = annotation_export.export_bytes(store)
    later = "2999-01-01T00:00:00+00:00"
    with AnnotationStore.memory() as fresh:
        fresh.meta_set(INSTRUCTIONS_SINCE, later)
        annotation_export.restore_rows(fresh, annotation_export.parse_export(data))
        assert fresh.meta_get(INSTRUCTIONS_SINCE) == later


def test_the_bundle_carries_what_the_jsonl_does_not(rich, tmp_path):
    bundle = tmp_path / "bundle"
    applied("export-dir", "--set", str(bundle))
    applied("export")
    counts = {
        table: scalar(f"SELECT count(*) FROM {table}")
        for table in ("batch_instructions", "user_words", "records", "links")
    }
    assert counts["batch_instructions"] and counts["user_words"]
    project = second_project(tmp_path)
    m("restore-export", str(bundle), "--project", project, "--apply")
    with AnnotationStore.open_for_preview(project) as store:
        for table, count in counts.items():
            found = store.conn.execute(f"SELECT count(*) FROM {table}").fetchone()
            assert found[0] == count
        batch = scalar("SELECT batch_id FROM batch_instructions LIMIT 1")
        assert ms.batch_view(store, batch)["state"] in ("open", "delivered", "notes")


def test_restore_store_refuses_to_replace_even_a_lone_blueprint(tmp_path):
    from test_discussions import command
    from writekit import registered_vault

    registered_vault(tmp_path)
    backup = tmp_path / "annotations.jsonl"
    with AnnotationStore.open("mockid") as store:
        store.create_round("toy", title="Example")
        backup.write_bytes(annotation_export.export_bytes(store))
        store.conn.execute(
            "INSERT INTO blueprint_versions(seq,status,author,created_at)"
            " VALUES(1, 'proposed', 'agent:test', '2026-01-01')"
        )
    for args in ((), ("--apply",)):
        result = command("restore-store", "--from", str(backup), "--replace",
                         *args, code=5)
        assert result["error"]["code"] == "RESTORE_NEEDS_BUNDLE"
        assert "blueprint_versions" in result["error"]["message"]
    with AnnotationStore.open_for_preview("mockid") as store:
        row = store.conn.execute("SELECT status FROM blueprint_versions").fetchone()
        assert row[0] == "proposed"

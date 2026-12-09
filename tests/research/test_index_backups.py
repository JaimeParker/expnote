"""The note index skips the adopt backup folder of the project state directory."""

from __future__ import annotations

from datetime import UTC, datetime

from minivault import PLAN_PATH, write
from readkit import data, index_rows
from writekit import registered_vault, run

from expnote.research import methodology_adopt as adopt
from expnote.research.registry import open_project

HEX = "a" * 64
STAMP = "adopt-20200101T000000Z"


def split_project(tmp_path):
    _, project = registered_vault(tmp_path)
    out = run("project", "migrate-layout", "mockid", "--apply")
    assert out["_exit"] == 0, out
    return project, open_project("mockid").resolved.research_dir


def rows(sql):
    return index_rows(open_project("mockid").resolved.index_id, sql)


def plan_rows():
    return rows(
        "SELECT f.rel FROM notes n JOIN files f ON f.id = n.file_id "
        "WHERE n.entity_id = 'PLAN-900A'"
    )


def test_hand_made_backup_copy_is_not_indexed(tmp_path):
    project, state = split_project(tmp_path)
    copy = state / "backups" / STAMP / "revisions" / f"{HEX}.md"
    write(copy, (project / PLAN_PATH).read_text(encoding="utf-8"))
    data("reindex", "--full")
    assert len(plan_rows()) == 1
    assert not [r for r in rows("SELECT rel FROM files") if "/backups/" in r["rel"]]


def test_adopt_backup_writer_output_is_not_indexed(tmp_path):
    project, state = split_project(tmp_path)
    kept = state / "revisions" / f"{HEX}.md"
    write(kept, (project / PLAN_PATH).read_text(encoding="utf-8"))
    context = open_project("mockid")
    target = adopt.write_backup(context, datetime(2020, 1, 1, tzinfo=UTC))
    assert (target / "revisions" / kept.name).is_file()
    assert target.parent == state / adopt.BACKUP_DIR
    data("reindex", "--full")
    assert len(plan_rows()) == 1
    assert not [r for r in rows("SELECT rel FROM files") if "/backups/" in r["rel"]]

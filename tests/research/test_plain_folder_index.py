"""A project whose folder IS the vault root (plain folder, no `.obsidian/`).

The vault-relative prefix of such a project is empty, so indexing, snapshots,
search, checks and rendering must treat every file as in-project.
"""

from __future__ import annotations

import pytest
from readkit import data, run

from expnote.research.index import (
    project_prefixes,
    project_rel,
    refresh_index,
    rel_prefix,
    snapshot_from_index,
)
from expnote.research.registry import open_project
from expnote.research.render import LinkResolver
from expnote.research.view import open_view

PLAN_ID = "PLAN-001"


@pytest.fixture
def plain(tmp_path):
    folder = tmp_path / "plain"
    (folder / "images").mkdir(parents=True)
    body = run(
        "project", "init", "--project-dir", folder, "--id", "mockid",
        "--images-dir", folder / "images", "--apply",
    )  # fmt: skip
    assert body["_exit"] == 0, body
    new = run("new", "plan", "--id", PLAN_ID, "--title", "Demo plan", "--apply")
    assert new["_exit"] == 0, new
    assert not (folder / ".obsidian").exists()
    return folder


def test_prefix_helpers_are_empty_for_a_plain_folder(plain):
    context = open_project("mockid")
    assert context.resolved.project_dir == context.resolved.vault_root
    assert project_rel(context) == ""
    assert rel_prefix(context) == ""
    assert project_prefixes(context) == [("", "mockid")]


def test_prefix_helpers_for_a_nested_project(tmp_path):
    root = tmp_path / "vault"
    project = root / "10 Projects" / "Demo"
    (project / "images").mkdir(parents=True)
    (root / ".obsidian").mkdir()
    body = run(
        "project", "init", "--project-dir", project, "--id", "mockid",
        "--images-dir", project / "images", "--apply",
    )  # fmt: skip
    assert body["_exit"] == 0, body
    context = open_project("mockid")
    assert project_rel(context) == "10 Projects/Demo"
    assert rel_prefix(context) == "10 Projects/Demo/"


def test_snapshot_and_vault_rel_cover_every_note(plain):
    context = open_project("mockid")
    refresh_index(context)
    view = open_view("mockid")
    try:
        rels = sorted(note.rel for note in view.snapshot.notes)
        assert "plans/PLAN-001--Demo plan.md" in rels
        assert view.prefix == ""
        assert view.vault_rel("plans/x.md") == "plans/x.md"
        plan = next(n for n in view.snapshot.notes if n.rel.startswith("plans/"))
        assert view.vault_rel(plan) == plan.rel
        assert view.abs_path(plan) == plain / plan.rel
        direct = snapshot_from_index(context, view.conn)
        assert sorted(n.rel for n in direct.notes) == rels
    finally:
        view.close()


def test_plan_list_and_search_find_the_note(plain):
    plans = data("plan", "list")["plans"]
    assert [p["id"] for p in plans] == [PLAN_ID]
    hits = data("search", "Demo")["hits"]
    assert any("PLAN-001" in str(hit) for hit in hits)


def test_check_counts_project_notes(plain):
    body = data("check")
    assert body["scope"]["projectNotes"] >= 2


def test_index_assigns_every_file_to_the_project(plain):
    context = open_project("mockid")
    refresh_index(context)
    view = open_view("mockid", refresh=False)
    try:
        rows = view.conn.execute("SELECT rel, project_id FROM files").fetchall()
        assert rows
        assert {row["project_id"] for row in rows} == {"mockid"}
    finally:
        view.close()


def test_conflict_files_and_doctor_work_without_a_prefix(plain):
    conflict = "plans/Demo.sync-conflict-20260101-000000-AAAAAAA.md"
    (plain / conflict).write_text("x", encoding="utf-8")
    todos = data("todo", "list")["todos"]
    assert [t["ref"] for t in todos if t["kind"] == "sync-conflict-file"] == [conflict]
    checks = {c["id"]: c for c in data("doctor")["checks"]}
    assert checks["sync-conflicts"]["status"] == "warn"
    assert checks["untyped-plans"]["status"] == "ok"


def test_render_resolves_a_note_of_a_plain_folder(plain):
    context = open_project("mockid")
    refresh_index(context)
    view = open_view("mockid", refresh=False)
    try:
        row = LinkResolver(view, False).row("PLAN-001--Demo plan")
        assert row is not None and row["rel"] == "plans/PLAN-001--Demo plan.md"
    finally:
        view.close()


# ---- symlinks are skipped the same way everywhere ----


def test_symlinked_folders_are_counted_whatever_their_name(plain, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("outside text\n", encoding="utf-8")
    before = data("reindex")["symlinkSkipped"]
    (plain / "loop").symlink_to(plain, target_is_directory=True)
    (plain / ".hidden-link").symlink_to(outside, target_is_directory=True)
    (plain / "plans" / "linked").symlink_to(outside, target_is_directory=True)
    after = data("reindex")
    assert after["symlinkSkipped"] == before + 3
    assert data("search", "outside")["hits"] == []


def test_index_reads_never_follow_a_file_swapped_for_a_symlink(plain, tmp_path):
    from expnote.research.index import _read_many

    outside = tmp_path / "outside.md"
    outside.write_text("outside text\n", encoding="utf-8")
    (plain / "linked.md").symlink_to(outside)
    (plain / "real.md").write_text("real text\n", encoding="utf-8")
    resolved = open_project("mockid").resolved
    assert _read_many(resolved, ["linked.md", "real.md", "missing.md"]) == {
        "real.md": b"real text\n"
    }


def test_snapshot_reads_skip_symlinked_files(plain, tmp_path):
    from expnote.research.snapshot import _read_notes, _read_text, scan_vault

    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n\nleaked text\n", encoding="utf-8")
    (plain / "linked-note.md").symlink_to(outside)
    (plain / "linked-image.png").symlink_to(outside)
    assert _read_text(plain / "linked-note.md") is None
    assert _read_text(plain / "missing.md") is None
    (plain / "real.md").write_text("real\n", encoding="utf-8")
    assert _read_text(plain / "real.md") == "real\n"
    context = open_project("mockid")
    rels = [note.rel for note in _read_notes(plain, context.profile)]
    assert "real.md" in rels and "linked-note.md" not in rels
    snapshot = scan_vault(context)
    assert "linked-note.md" not in [note.rel for note in snapshot.notes]
    assert "linked-note" not in snapshot.md_index
    assert "linked-image.png" not in snapshot.rel_attach
    assert "linked-image.png" not in snapshot.attach_index


def test_snapshot_fallback_tables_are_not_read_through_a_symlink(plain, tmp_path):
    from expnote.research.snapshot import scan_vault

    context = open_project("mockid")
    register = plain / context.profile.deviation_register
    secret = tmp_path / "register.md"
    secret.write_text("| ID | x |\n|---|---|\n| D-1 | leaked |\n", encoding="utf-8")
    register.parent.mkdir(parents=True, exist_ok=True)
    register.symlink_to(secret)
    assert scan_vault(context).deviations == {}

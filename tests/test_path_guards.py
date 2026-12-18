"""Path guards: one shared leaf module, and every feature that uses it.

Covers `expnote.path_guard` itself, file symlinks in the research index, the
registry's realpath containment, demo deletion safety, topic import and
`summary scaffold --write`, run-media roots, Markdown projection containment,
the fail-closed research-vault check, `run rename` and `workspace pack`.
All content is synthetic; the project id is `mockid`.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tarfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).parent / "research"))

from minivault import PROFILE_FIXTURE  # noqa: E402
from readkit import data, run  # noqa: E402
from writekit import invoke, registered_vault  # noqa: E402

from expnote import cli as cli_module  # noqa: E402
from expnote import path_guard  # noqa: E402
from expnote.cli import app  # noqa: E402
from expnote.markdown import (  # noqa: E402
    ANALYSIS_START,
    MANAGED_START,
    projection_conflicts,
    retire_projected_note,
    run_note_filename,
    sync_markdown,
)
from expnote.path_guard import (  # noqa: E402
    NotRegularFileError,
    PathGuardError,
    is_under,
    open_regular_fd,
    open_regular_nofollow,
    refuse_internal_homes,
    resolve_within,
)
from expnote.research import demo  # noqa: E402
from expnote.research.errors import ResearchError  # noqa: E402
from expnote.research.registry import (  # noqa: E402
    ProjectEntry,
    load_registry,
    register_project,
    registry_path,
    revalidate,
)
from expnote.run_media import roots  # noqa: E402
from expnote.run_media.serve import NotServable, locate  # noqa: E402
from expnote.workspace import (  # noqa: E402
    ProjectionDisabled,
    config_home,
    data_home,
    research_vault_overlapping,
)
from tests.test_projection_guard import _add_run, _init_workspace  # noqa: E402

runner = CliRunner()
PROFILE_NAME = PROFILE_FIXTURE.name
AUTHOR = "> - Model: m\n> - Dispatcher: main\n> - Date: 2026-12-03\n> - Status: done\n"


def cli(*args, ok=True):
    result = runner.invoke(app, [str(a) for a in args])
    if ok:
        assert result.exit_code == 0, (args, result.output)
    return result


# ---- expnote.path_guard ----


def test_is_under_compares_path_components():
    assert is_under(Path("/a/b"), Path("/a/b"))
    assert is_under(Path("/a/b/c"), Path("/a/b"))
    assert not is_under(Path("/a/bc"), Path("/a/b"))
    assert not is_under(Path("/a"), Path("/a/b"))
    assert not is_under(Path("rel"), Path("/a"))


def test_resolve_within_accepts_paths_inside_and_missing_targets(tmp_path):
    (tmp_path / "sub").mkdir()
    assert resolve_within(tmp_path, "sub/new.md") == (tmp_path / "sub" / "new.md")
    assert resolve_within(tmp_path, tmp_path / "sub") == tmp_path / "sub"
    assert resolve_within(tmp_path, ".") == tmp_path.resolve()


def test_resolve_within_refuses_escapes(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    for bad in ("../outside.md", "a/../../outside.md", str(tmp_path / "outside.md")):
        with pytest.raises(PathGuardError):
            resolve_within(root, bad)
    with pytest.raises(PathGuardError):
        resolve_within(root, "a\0b")
    assert issubclass(PathGuardError, ValueError)


def test_resolve_within_refuses_symlinks_unless_allowed(tmp_path):
    root = tmp_path / "root"
    inner = root / "real"
    inner.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "to-outside").symlink_to(outside, target_is_directory=True)
    (root / "to-inner").symlink_to(inner, target_is_directory=True)
    with pytest.raises(PathGuardError):
        resolve_within(root, "to-outside/x.md")
    with pytest.raises(PathGuardError):
        resolve_within(root, "to-inner/x.md")
    # allowed, the link must still end up inside the root
    assert resolve_within(root, "to-inner/x.md", allow_symlinks=True) == (
        inner.resolve() / "x.md"
    )
    with pytest.raises(PathGuardError):
        resolve_within(root, "to-outside/x.md", allow_symlinks=True)


def test_refuse_internal_homes(tmp_path):
    config_dir, data_dir = config_home(), data_home()
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    for bad in (
        config_dir,
        config_dir / "x",
        data_dir,
        data_dir / "workspaces" / "w",
        data_dir.parent,
    ):
        with pytest.raises(PathGuardError, match="home"):
            refuse_internal_homes(bad)
    other = tmp_path / "elsewhere"
    other.mkdir()
    refuse_internal_homes(other)


def test_open_regular_nofollow(tmp_path):
    regular = tmp_path / "a.md"
    regular.write_bytes(b"bytes")
    assert open_regular_nofollow(regular) == b"bytes"
    assert open_regular_nofollow(tmp_path / "missing.md") is None
    assert open_regular_nofollow(tmp_path / "missing" / "deeper.md") is None
    link = tmp_path / "link.md"
    link.symlink_to(regular)
    with pytest.raises(NotRegularFileError):
        open_regular_nofollow(link)
    dangling = tmp_path / "dangling.md"
    dangling.symlink_to(tmp_path / "nowhere")
    with pytest.raises(NotRegularFileError):
        open_regular_nofollow(dangling)
    with pytest.raises(NotRegularFileError):
        open_regular_nofollow(tmp_path)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(NotRegularFileError):
        open_regular_nofollow(fifo)


def test_resolve_within_inspects_components_before_collapsing_dotdot(tmp_path):
    root = tmp_path / "root"
    inner = root / "real"
    inner.mkdir(parents=True)
    (root / "link").symlink_to(inner, target_is_directory=True)
    # `link/..` is `root` physically; read lexically it hides the link.
    with pytest.raises(PathGuardError, match="symbolic link"):
        resolve_within(root, "link/../x.md")
    assert resolve_within(root, "link/../x.md", allow_symlinks=True) == (
        root.resolve() / "x.md"
    )
    # a plain `..` that stays inside is still fine
    assert resolve_within(root, "real/../y.md") == root.resolve() / "y.md"
    # the returned path is the resolved one
    (tmp_path / "alias").symlink_to(root, target_is_directory=True)
    assert resolve_within(tmp_path / "alias", "real") == inner.resolve()


def test_refuse_internal_homes_resolves_before_normalising_dotdot(tmp_path):
    inside = config_home() / "inner"
    inside.mkdir(parents=True)
    data_home().mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(inside, target_is_directory=True)
    # physically `link/..` is the config home; abspath alone would say `tmp_path`
    with pytest.raises(PathGuardError, match="config home"):
        refuse_internal_homes(link / "..")


def _fd_count() -> int:
    return len(os.listdir("/proc/self/fd"))


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
def test_open_regular_nofollow_closes_the_descriptor_when_a_file_became_a_dir(
    tmp_path, monkeypatch
):
    target = tmp_path / "swapped"
    target.mkdir()
    real_lstat = os.lstat
    regular = tmp_path / "plain.md"
    regular.write_bytes(b"x")

    def fake_lstat(path, *args, **kwargs):  # the path still looked like a file
        return real_lstat(regular if Path(path) == target else path, *args, **kwargs)

    monkeypatch.setattr(path_guard.os, "lstat", fake_lstat)
    before = _fd_count()
    with pytest.raises(NotRegularFileError):
        open_regular_nofollow(target)
    with pytest.raises(NotRegularFileError):
        open_regular_fd(target)
    assert _fd_count() == before


def test_open_regular_fd_returns_a_readable_descriptor(tmp_path):
    regular = tmp_path / "a.md"
    regular.write_bytes(b"abc")
    fd = open_regular_fd(regular)
    try:
        assert os.read(fd, 10) == b"abc"
    finally:
        os.close(fd)
    assert open_regular_fd(tmp_path / "missing.md") is None


def test_path_guard_is_a_leaf_module():
    source = Path(path_guard.__file__).read_text(encoding="utf-8")
    top_level = [
        line for line in source.splitlines() if re.match(r"(from|import) expnote", line)
    ]
    assert top_level == []


# ---- file symlinks in the research index ----


@pytest.fixture
def plain(tmp_path):
    folder = tmp_path / "plain"
    (folder / "images").mkdir(parents=True)
    body = run(
        "project", "init", "--project-dir", folder, "--id", "mockid",
        "--images-dir", folder / "images", "--apply",
    )  # fmt: skip
    assert body["_exit"] == 0, body
    return folder


def test_the_index_skips_file_and_folder_symlinks(plain, tmp_path):
    before = data("reindex")
    assert before["symlinkSkipped"] == 0
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("outside text\n", encoding="utf-8")
    (outside / "inner.md").write_text("inner\n", encoding="utf-8")
    (plain / "linked-note.md").symlink_to(outside / "secret.md")
    (plain / "linked-dir").symlink_to(outside, target_is_directory=True)
    (plain / "dangling.md").symlink_to(outside / "missing.md")
    after = data("reindex")
    assert after["symlinkSkipped"] == 3
    assert after["files"] == before["files"] and after["notes"] == before["notes"]
    for key in ("files", "notes", "linksResolved", "conflictFiles", "elapsedMs"):
        assert key in after
    hits = data("search", "outside")["hits"]
    assert hits == []


# ---- registry realpath containment ----


def _vault_with_linked_project(tmp_path):
    root = tmp_path / "vault"
    (root / "images").mkdir(parents=True)
    outside = tmp_path / "outside" / "proj"
    outside.mkdir(parents=True)
    shutil.copy(PROFILE_FIXTURE, outside / PROFILE_NAME)
    (root / "proj").symlink_to(outside, target_is_directory=True)
    return root, outside


def _entry(root: Path, **extra) -> ProjectEntry:
    return ProjectEntry(
        id="mockid",
        name="Demo",
        vault_id="v1",
        vault_root=str(root),
        project_dir=str(root / "proj"),
        images_dir=str(root / "images"),
        profile_note=str(root / "proj" / PROFILE_NAME),
        **extra,
    )


def test_register_refuses_a_project_dir_whose_realpath_leaves_the_vault(tmp_path):
    root, _ = _vault_with_linked_project(tmp_path)
    with pytest.raises(ResearchError) as error:
        register_project(
            vault_root=root,
            project_dir=root / "proj",
            images_dir=root / "images",
            profile_note=root / "proj" / PROFILE_NAME,
        )
    assert error.value.code == "USAGE_PATH_OUTSIDE_VAULT"
    assert not registry_path().exists()


def test_revalidate_refuses_a_registered_project_that_now_leaves_the_vault(tmp_path):
    root, _ = _vault_with_linked_project(tmp_path)
    with pytest.raises(ResearchError) as error:
        revalidate(_entry(root))
    assert error.value.code == "USAGE_PATH_OUTSIDE_VAULT"
    assert "symbolic link" in error.value.message


def test_revalidate_still_rebases_drive_letters_lexically(tmp_path):
    root = tmp_path / "vault"
    (root / "proj").mkdir(parents=True)
    (root / "images").mkdir()
    shutil.copy(PROFILE_FIXTURE, root / "proj" / PROFILE_NAME)
    entry = ProjectEntry(
        id="mockid",
        name="Demo",
        vault_id="v1",
        vault_root="D:/vault",
        vault_root_alternates=[str(root)],
        project_dir="D:/vault/proj",
        images_dir="D:/vault/images",
        profile_note=f"D:/vault/proj/{PROFILE_NAME}",
    )
    resolved = revalidate(entry)
    assert resolved.vault_root == root
    assert resolved.project_dir == root / "proj"
    assert "instead of D:/vault" in resolved.path_note


# ---- demo deletion safety ----


def _demo_marker(root: Path, workspace_dir: Path) -> None:
    root.mkdir(parents=True)
    marker = {
        "id": demo.metadata()["id"],
        "workspaceDir": str(workspace_dir),
        "complete": True,
    }
    (root / demo.MARKER_FILE).write_text(json.dumps(marker), encoding="utf-8")


def test_demo_remove_refuses_a_workspace_dir_that_escapes_with_dotdot(tmp_path):
    victim = data_home().parent / "victim"
    victim.mkdir(parents=True)
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    root = tmp_path / "demo"
    _demo_marker(root, data_home() / "workspaces" / ".." / ".." / "victim")
    with pytest.raises(ResearchError) as error:
        demo.remove(root)
    assert error.value.code == "DEMO_MARKER_MISMATCH"
    assert (victim / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert (root / demo.MARKER_FILE).is_file()  # nothing was deleted


def test_demo_remove_refuses_a_symlinked_workspace_dir(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    link = data_home() / "workspaces" / "linked"
    link.parent.mkdir(parents=True)
    link.symlink_to(victim, target_is_directory=True)
    root = tmp_path / "demo"
    _demo_marker(root, link)
    with pytest.raises(ResearchError) as error:
        demo.remove(root)
    assert error.value.code == "DEMO_MARKER_MISMATCH"
    assert (victim / "keep.txt").is_file()
    assert (root / demo.MARKER_FILE).is_file()


def test_demo_remove_refuses_the_data_home_itself(tmp_path):
    data_home().mkdir(parents=True)
    (data_home() / "keep.txt").write_text("keep", encoding="utf-8")
    root = tmp_path / "demo"
    _demo_marker(root, data_home())
    with pytest.raises(ResearchError) as error:
        demo.remove(root)
    assert error.value.code == "DEMO_MARKER_MISMATCH"
    assert (data_home() / "keep.txt").is_file()


def test_demo_remove_refuses_a_root_that_holds_a_home(tmp_path):
    config_home().mkdir(parents=True)
    root = config_home().parent  # holds the config home
    (root / demo.MARKER_FILE).write_text(
        json.dumps({"id": demo.metadata()["id"], "workspaceDir": str(tmp_path)}),
        encoding="utf-8",
    )
    with pytest.raises(ResearchError) as error:
        demo.remove(root)
    assert error.value.code == "DEMO_MARKER_MISMATCH"
    assert config_home().is_dir()


def _own_workspace() -> Path:
    return data_home() / "workspaces" / demo.metadata()["workspace"]


def test_demo_remove_still_deletes_its_own_workspace(tmp_path):
    workspace = _own_workspace()
    workspace.mkdir(parents=True)
    (workspace / "expnote.sqlite").write_text("x", encoding="utf-8")
    root = tmp_path / "demo"
    _demo_marker(root, workspace)
    result = demo.remove(root)
    assert result["removed"] is True
    assert not root.exists() and not workspace.exists()


@pytest.mark.parametrize(
    "spelling",
    ["workspaces", "workspaces/../research", "workspaces/another", "outside"],
)
def test_demo_remove_requires_the_exact_expected_workspace_dir(tmp_path, spelling):
    """The marker's `workspaceDir` must equal the sample's own workspace."""
    own = _own_workspace()
    own.mkdir(parents=True)
    (own / "expnote.sqlite").write_text("x", encoding="utf-8")
    keep = []
    for folder in ("workspaces/another", "research"):
        (data_home() / folder).mkdir(parents=True, exist_ok=True)
        keep.append(data_home() / folder / "keep.txt")
    (tmp_path / "outside").mkdir()
    keep.append(tmp_path / "outside" / "keep.txt")
    for path in keep:
        path.write_text("keep", encoding="utf-8")
    named = tmp_path / "outside" if spelling == "outside" else data_home() / spelling
    root = tmp_path / "demo"
    _demo_marker(root, named)
    with pytest.raises(ResearchError) as error:
        demo.remove(root)
    assert error.value.code == "DEMO_MARKER_MISMATCH"
    # refused before anything was deleted
    assert (root / demo.MARKER_FILE).is_file()
    assert (own / "expnote.sqlite").is_file()
    assert all(path.is_file() for path in keep)


def test_demo_remove_refuses_when_its_own_workspace_dir_is_a_symlink(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    own = _own_workspace()
    own.parent.mkdir(parents=True)
    own.symlink_to(victim, target_is_directory=True)
    root = tmp_path / "demo"
    _demo_marker(root, own)
    with pytest.raises(ResearchError) as error:
        demo.remove(root)
    assert error.value.code == "DEMO_MARKER_MISMATCH"
    assert (victim / "keep.txt").is_file()


# ---- topic import and `summary scaffold --write` ----


def discuss(*args, code=0):
    result = invoke("discuss", *args, "--json")
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def topic_source(tmp_path: Path) -> Path:
    source = tmp_path / "src" / "20261201_toy"
    write(source / "10_opening.md", "# Opening\n\n" + AUTHOR + "\n## 1 Q\n\nWhy a?\n")
    write(source / "11_summary.md", "# Summary\n\n" + AUTHOR + "\n## 1 Recap\n\nOk.\n")
    return source


def test_topic_import_refuses_a_symlinked_markdown_file(tmp_path):
    registered_vault(tmp_path)
    source = topic_source(tmp_path)
    secret = write(tmp_path / "private" / "secret.md", "# Secret\n\n" + AUTHOR)
    (source / "12_leak.md").symlink_to(secret)
    error = discuss("import", source, "--topic", "toy", "--apply", code=5)["error"]
    assert error["code"] == "CONFLICT" and "not a regular file" in error["message"]
    assert "12_leak.md" in error["message"]
    # nothing was imported, and the target is untouched
    assert "toy" not in invoke("discuss", "topic", "list", "--json").stdout
    assert secret.read_text(encoding="utf-8").startswith("# Secret")
    (source / "12_leak.md").unlink()
    discuss("import", source, "--topic", "toy", "--apply")


def _imported_topic(tmp_path: Path) -> Path:
    registered_vault(tmp_path)
    discuss("import", topic_source(tmp_path), "--topic", "toy", "--apply")
    from expnote.research.registry import open_project
    from expnote.research.storage_paths import document_dir

    context = open_project("mockid")
    return document_dir(context.resolved, context.profile, "discuss") / "toy"


def scaffold(write_to: str, code: int):
    return discuss(
        "summary", "scaffold", "--model", "m", "--dispatcher", "d",
        "--write", write_to, code=code,
    )  # fmt: skip


def test_scaffold_write_stays_inside_the_topic_folder(tmp_path):
    topic = _imported_topic(tmp_path)
    escape = topic.parent.parent / "escape.md"
    absolute = tmp_path / "absolute.md"
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    (topic / "linked").symlink_to(outside, target_is_directory=True)
    (topic / "taken.md").write_text("mine", encoding="utf-8")
    (topic / "dangling.md").symlink_to(tmp_path / "planted.md")
    for target in ("../../escape.md", str(absolute), "linked/x.md", "dangling.md"):
        error = scaffold(target, 2)["error"]
        assert error["code"] == "USAGE_BAD_PATH", target
    assert scaffold("taken.md", 5)["error"]["code"] == "CONFLICT"
    assert not escape.exists() and not absolute.exists()
    assert not (outside / "x.md").exists() and not (tmp_path / "planted.md").exists()
    assert (topic / "taken.md").read_text(encoding="utf-8") == "mine"
    written = scaffold("sub/12_summary.md", 0)["data"]["written"]
    assert Path(written) == topic.resolve() / "sub" / "12_summary.md"
    assert Path(written).is_file()


# ---- run-media roots and serving ----


def test_run_media_root_cannot_be_or_hold_or_sit_in_the_data_home(tmp_path):
    data_dir = data_home()
    (data_dir / "workspaces" / "w").mkdir(parents=True)
    for bad in (data_dir, data_dir / "workspaces" / "w", data_dir.parent):
        with pytest.raises(roots.RootError, match="data home"):
            roots.validate_root(str(bad))
    (config_home() / "inner").mkdir(parents=True)
    with pytest.raises(roots.RootError, match="config home"):
        roots.validate_root(str(config_home() / "inner"))
    ok = tmp_path / "media"
    ok.mkdir()
    assert roots.validate_root(str(ok)) == ok.resolve()


def test_stored_root_in_the_data_home_is_dropped(tmp_path):
    data_dir = data_home() / "workspaces" / "w"
    data_dir.mkdir(parents=True)
    keep = tmp_path / "media"
    keep.mkdir()
    config_home().mkdir(parents=True)
    document = {
        "kind": roots.KIND,
        "schema_version": 1,
        "roots": [str(data_dir), str(keep)],
    }
    roots.roots_path().write_text(json.dumps(document), encoding="utf-8")
    assert roots.load_roots() == [keep.resolve()]


def test_serve_does_not_reach_the_data_home_through_a_wider_workspace_root(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    secret = data_home() / "other-workspace" / "secret.png"
    secret.parent.mkdir(parents=True)
    secret.write_bytes(b"png")
    fine = tmp_path / "fine.png"
    fine.write_bytes(b"png")
    with pytest.raises(NotServable):
        locate(str(secret), None, tmp_path, state)
    assert locate(str(fine), None, tmp_path, state).path == fine.resolve()
    # a workspace living in the data home may serve its own files
    own = data_home() / "workspaces" / "own"
    own.mkdir(parents=True)
    media = own / "plot.png"
    media.write_bytes(b"png")
    assert locate(str(media), None, tmp_path, own).path == media.resolve()


@pytest.mark.parametrize("wide", ["", "research", "workspaces"])
def test_serve_refuses_data_home_files_for_a_root_set_to_the_data_home(
    tmp_path, wide
):
    """A configured root of the data home (or a folder of it) reaches nothing."""
    configured = data_home() / wide if wide else data_home()
    secret = data_home() / "workspaces" / "other" / "expnote.sqlite"
    secret.parent.mkdir(parents=True)
    secret.write_bytes(b"sqlite")
    (data_home() / "research").mkdir(exist_ok=True)
    research_file = data_home() / "research" / "private.png"
    research_file.write_bytes(b"png")
    own = data_home() / "workspaces" / "own"
    own.mkdir(parents=True)
    own_media = own / "plot.png"
    own_media.write_bytes(b"png")
    outside_state = tmp_path / "state"
    outside_state.mkdir()
    for state in (None, outside_state, own):
        for target in (secret, research_file):
            with pytest.raises(NotServable):
                locate(str(target), None, configured, state)
    # the workspace state directory itself still serves its own media
    assert locate(str(own_media), None, configured, own).path == own_media.resolve()


def test_serve_refuses_a_state_dir_that_is_not_a_single_workspace(tmp_path):
    workspaces = data_home() / "workspaces"
    (workspaces / "w").mkdir(parents=True)
    secret = workspaces / "w" / "plot.png"
    secret.write_bytes(b"png")
    for state in (workspaces, data_home(), data_home() / "research"):
        state.mkdir(exist_ok=True)
        with pytest.raises(NotServable):
            locate(str(secret), None, tmp_path, state)


# ---- Markdown projection ----


def set_config(state: Path, key: str, value: str) -> None:
    path = state / "config.toml"
    text = path.read_text(encoding="utf-8")
    line = f'{key} = "{value}"'
    if re.search(rf"(?m)^{key} = .*$", text):
        text = re.sub(rf"(?m)^{key} = .*$", lambda _: line, text)
    else:
        text += line + "\n"
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def projection(tmp_path):
    vault = tmp_path / "vault"
    state = tmp_path / "state"
    vault.mkdir()
    _init_workspace(state, vault)
    _add_run(state, "run1")
    return vault, state


def test_sync_writes_inside_the_root(projection):
    vault, state = projection
    summary = sync_markdown(vault, state_dir=state)
    assert summary["run_notes"] == 1
    note = vault / "notes" / "runs" / run_note_filename("run1")
    assert note.read_text(encoding="utf-8").startswith(MANAGED_START)


def test_sync_refuses_dirs_that_escape_the_root(projection, tmp_path):
    vault, state = projection
    for key in ("notes_dir", "docs_dir"):
        set_config(state, key, "../escaped")
        with pytest.raises(ProjectionDisabled, match=key):
            sync_markdown(vault, state_dir=state)
        assert not (tmp_path / "escaped").exists()
        set_config(state, key, "notes/ok")
    set_config(state, "index_path", "../../escaped-index.md")
    with pytest.raises(ProjectionDisabled, match="index path"):
        sync_markdown(vault, state_dir=state)
    assert not (tmp_path.parent / "escaped-index.md").exists()


def test_sync_refuses_a_symlinked_notes_dir(projection, tmp_path):
    vault, state = projection
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.rmtree(vault / "notes")
    (vault / "notes").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(ProjectionDisabled, match="notes_dir"):
        sync_markdown(vault, state_dir=state)
    assert list(elsewhere.iterdir()) == []


def test_sync_never_writes_through_a_symlinked_note(projection, tmp_path):
    vault, state = projection
    notes = vault / "notes" / "runs"
    notes.mkdir(parents=True, exist_ok=True)
    precious = write(tmp_path / "precious.md", "precious\n")
    (notes / run_note_filename("run1")).symlink_to(precious)
    with pytest.raises(ProjectionDisabled, match="regular file"):
        sync_markdown(vault, state_dir=state)
    assert precious.read_text(encoding="utf-8") == "precious\n"


def test_sync_keeps_text_outside_the_managed_block_and_the_collection_marker(
    projection,
):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    note.write_text(
        note.read_text(encoding="utf-8") + "\nmy own words\n", encoding="utf-8"
    )
    sync_markdown(vault, state_dir=state)
    text = note.read_text(encoding="utf-8")
    assert text.startswith(MANAGED_START) and text.endswith("my own words\n")


# ---- the research registry fails closed ----


def test_a_missing_registry_means_no_vaults(projection, tmp_path):
    vault, state = projection
    assert not registry_path().exists()
    assert research_vault_overlapping(vault) is None
    assert sync_markdown(vault, state_dir=state)["run_notes"] == 1


def test_a_corrupt_registry_refuses_projection(projection, tmp_path):
    vault, state = projection
    registry_path().parent.mkdir(parents=True, exist_ok=True)
    registry_path().write_text("this is [not toml", encoding="utf-8")
    with pytest.raises(ProjectionDisabled, match="registry"):
        research_vault_overlapping(vault)
    with pytest.raises(ProjectionDisabled, match="registry"):
        sync_markdown(vault, state_dir=state)
    assert list(vault.rglob("*.md")) == []
    result = cli(
        "init", "--workspace-dir", tmp_path / "state2", "--obsidian-root", vault,
        ok=False,
    )  # fmt: skip
    assert result.exit_code == 2
    assert "registry" in re.sub(r"[│╭╮╰╯─\s]+", " ", result.output)
    assert not (tmp_path / "state2").exists()


# ---- run rename ----


def _rename(state: Path, new_id: str = "run1b") -> dict:
    result = cli("run", "rename", "run1", new_id, "--workspace-dir", state, "--json")
    return json.loads(result.output)


def test_run_rename_removes_a_note_that_is_only_the_managed_block(projection):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    result = _rename(state)
    assert result["stale_note_removed"] == str(note)
    assert not note.exists()


def test_run_rename_keeps_the_users_prose_around_the_managed_block(projection):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    block = note.read_text(encoding="utf-8")
    note.write_text("my preface\n\n" + block + "\nmy afterword\n", encoding="utf-8")
    result = _rename(state)
    assert result["stale_note_removed"] is None
    assert any("managed block" in warning for warning in result["warnings"])
    kept = note.read_text(encoding="utf-8")
    assert "my preface" in kept and "my afterword" in kept
    assert MANAGED_START not in kept


def test_run_rename_leaves_a_note_without_a_managed_block(projection):
    vault, state = projection
    note = vault / "notes" / "runs" / run_note_filename("run1")
    write(note, "hand-written note\n")
    result = _rename(state)
    assert result["stale_note_removed"] is None
    assert note.read_text(encoding="utf-8") == "hand-written note\n"


def _edit_analysis(note: Path, text: str) -> None:
    content = note.read_text(encoding="utf-8")
    assert "Write analysis here." in content
    note.write_text(content.replace("Write analysis here.", text), encoding="utf-8")


def test_run_rename_keeps_a_pure_managed_note_with_unimported_analysis(projection):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    _edit_analysis(note, "my unimported findings")
    before = note.read_bytes()
    result = _rename(state)
    assert result["stale_note_removed"] is None
    assert any("Analysis" in warning for warning in result["warnings"])
    assert note.read_bytes() == before  # not unlinked, stripped or rewritten


def test_run_rename_keeps_a_prose_note_with_unimported_analysis(projection):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    block = note.read_text(encoding="utf-8")
    note.write_text("my preface\n\n" + block + "\nmy afterword\n", encoding="utf-8")
    _edit_analysis(note, "my unimported findings")
    before = note.read_bytes()
    result = _rename(state)
    assert result["stale_note_removed"] is None
    assert any("Analysis" in warning for warning in result["warnings"])
    assert note.read_bytes() == before  # the whole stale note is untouched
    assert MANAGED_START in note.read_text(encoding="utf-8")


def test_run_rename_keeps_a_note_whose_analysis_cannot_be_verified(projection):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    conn = sqlite3.connect(state / "expnote.sqlite")
    try:
        conn.execute("UPDATE runs SET analysis_rendered_hash = ''")
        conn.commit()
    finally:
        conn.close()
    _edit_analysis(note, "no stored hash to compare with")
    before = note.read_bytes()
    result = _rename(state)
    assert result["stale_note_removed"] is None
    assert note.read_bytes() == before


def test_retire_projected_note_checks_the_analysis_hash(tmp_path):
    from expnote.markdown import ANALYSIS_END, MANAGED_END, _hash_text

    note = write(
        tmp_path / "n.md",
        f"{MANAGED_START}\n\n{ANALYSIS_START}\n\nmine\n\n{ANALYSIS_END}\n\n"
        f"{MANAGED_END}\n",
    )
    assert retire_projected_note(note, _hash_text("other")) == "edited"
    assert note.exists()
    assert retire_projected_note(note, _hash_text("mine")) == "removed"


def test_run_rename_never_follows_a_symlinked_note(projection, tmp_path):
    vault, state = projection
    precious = write(tmp_path / "precious.md", f"{MANAGED_START}\nx\n")
    note = vault / "notes" / "runs" / run_note_filename("run1")
    note.parent.mkdir(parents=True, exist_ok=True)
    note.symlink_to(precious)
    result = _rename(state)
    assert result["stale_note_removed"] is None
    assert any("regular file" in warning for warning in result["warnings"])
    assert precious.read_text(encoding="utf-8") == f"{MANAGED_START}\nx\n"
    assert note.is_symlink()


def test_retire_projected_note_outcomes(tmp_path):
    from expnote.markdown import ANALYSIS_END, MANAGED_END, _hash_text

    assert retire_projected_note(tmp_path / "missing.md", "") is None
    missing_markers = write(
        tmp_path / "no-analysis.md",
        f"{MANAGED_START}\n\nx\n\n{MANAGED_END}\n",
    )
    assert retire_projected_note(missing_markers, _hash_text("x")) == "edited"
    assert missing_markers.exists()
    empty_hash = write(
        tmp_path / "empty-hash.md",
        f"{MANAGED_START}\n\n{ANALYSIS_START}\n\nWrite analysis here.\n\n"
        f"{ANALYSIS_END}\n\n{MANAGED_END}\n",
    )
    assert retire_projected_note(empty_hash, "") == "edited"
    assert empty_hash.exists()
    duplicate_analysis = write(
        tmp_path / "dup-analysis.md",
        f"{MANAGED_START}\n\n{ANALYSIS_START}\n\nWrite analysis here.\n\n"
        f"{ANALYSIS_END}\n\n{ANALYSIS_START}\n\nunimported edit\n\n"
        f"{MANAGED_END}\n",
    )
    assert (
        retire_projected_note(duplicate_analysis, _hash_text("Write analysis here."))
        == "edited"
        and duplicate_analysis.exists()
    )
    verified = write(
        tmp_path / "verified.md",
        f"{MANAGED_START}\n\n{ANALYSIS_START}\n\nWrite analysis here.\n\n"
        f"{ANALYSIS_END}\n\n{MANAGED_END}\n",
    )
    assert (
        retire_projected_note(verified, _hash_text("Write analysis here.")) == "removed"
        and not verified.exists()
    )


# ---- workspace pack ----


@pytest.fixture
def source_workspace(tmp_path):
    state = tmp_path / "source-state"
    cli("init", "--workspace-dir", state, "--json")
    cli("topic", "add", "topic", "--workspace-dir", state, "--json")
    cli(
        "run",
        "add",
        "--workspace-dir",
        state,
        "--topic",
        "topic",
        "--run-id",
        "run1",
        "--json",
    )
    return state


def _members(archive_path: Path) -> list[str]:
    with tarfile.open(archive_path, "r:gz") as archive:
        return archive.getnames()


def test_pack_snapshots_a_live_wal_database_and_round_trips(source_workspace, tmp_path):
    state = source_workspace
    live = sqlite3.connect(state / "expnote.sqlite")
    try:
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("CREATE TABLE wal_probe(v TEXT)")
        live.execute("INSERT INTO wal_probe VALUES ('only-in-the-wal')")
        live.commit()
        assert (state / "expnote.sqlite-wal").stat().st_size > 0
        (state / "expnote.pre-collection-20260101T000000Z.sqlite").write_bytes(b"old")
        (state / "notes.bak").write_text("old", encoding="utf-8")
        (state / "wandb-cache").mkdir()
        (state / "wandb-cache" / "cached.json").write_text("{}", encoding="utf-8")

        archive_path = tmp_path / "out" / "workspace.tar.gz"
        cli("workspace", "pack", archive_path, "--workspace-dir", state, "--json")
    finally:
        live.close()

    names = _members(archive_path)
    assert "state/expnote.sqlite" in names and "state/wandb-cache/cached.json" in names
    assert not [n for n in names if n.endswith(("-wal", "-shm", ".bak"))]
    assert not [n for n in names if ".pre-" in n]
    assert not list(archive_path.parent.glob(".expnote-pack-*"))  # staging is gone

    target = tmp_path / "target-state"
    cli("workspace", "unpack", archive_path, "--workspace-dir", target, "--json")
    probe = sqlite3.connect(target / "expnote.sqlite")
    try:
        assert probe.execute("SELECT v FROM wal_probe").fetchall() == [
            ("only-in-the-wal",)
        ]
        assert probe.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        probe.close()
    rows = json.loads(cli("run", "list", "--workspace-dir", target, "--json").output)
    assert [row["id"] for row in rows] == ["run1"]


def test_pack_refuses_symlinks_and_hard_links(source_workspace, tmp_path):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    outside = write(tmp_path / "outside.txt", "outside")

    link = state / "link.txt"
    link.symlink_to(outside)
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and "symbolic link" in re.sub(
        r"[│╭╮╰╯─\s]+", " ", result.output
    )
    assert not archive_path.exists()
    link.unlink()

    (state / "dir-link").symlink_to(tmp_path, target_is_directory=True)
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and not archive_path.exists()
    (state / "dir-link").unlink()

    write(state / "first.txt", "same")
    os.link(state / "first.txt", state / "second.txt")
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and "hard link" in re.sub(
        r"[│╭╮╰╯─\s]+", " ", result.output
    )
    assert not archive_path.exists()
    (state / "second.txt").unlink()

    cli("workspace", "pack", archive_path, "--workspace-dir", state)
    assert archive_path.is_file()


def test_unpack_still_rejects_a_hard_link_member(tmp_path):
    archive_path = tmp_path / "bad.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        manifest = b"{}"
        info = tarfile.TarInfo("expnote-pack.json")
        info.size = len(manifest)
        archive.addfile(info, io.BytesIO(manifest))
        link = tarfile.TarInfo("state/linked")
        link.type = tarfile.LNKTYPE
        link.linkname = "state/other"
        archive.addfile(link)
    result = cli(
        "workspace", "unpack", archive_path, "--workspace-dir", tmp_path / "t", ok=False
    )
    assert result.exit_code != 0
    assert "unsafe archive member type" in result.output


# ---- CRLF Markdown is not a false edit conflict ----


def _crlf(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    path.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode())


def test_crlf_analysis_is_not_a_false_edit_conflict(projection):
    vault, state = projection
    cli(
        "run", "update", "run1", "--analysis", "line one\nline two",
        "--workspace-dir", state,
    )  # fmt: skip
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    _crlf(note)
    assert b"\r\n" in note.read_bytes()
    sync_markdown(vault, state_dir=state)  # no "has changed Analysis" refusal
    assert b"\r" not in note.read_bytes()
    assert "line one\nline two" in note.read_text(encoding="utf-8")


def test_crlf_document_body_is_not_a_false_edit_conflict(projection):
    vault, state = projection
    cli(
        "doc", "add", "--doc-id", "d1", "--collection-id", "default",
        "--title", "Doc", "--body", "para one\n\npara two",
        "--workspace-dir", state, "--json",
    )  # fmt: skip
    sync_markdown(vault, state_dir=state)
    docs = [p for p in (vault / "notes").rglob("d1.md")]
    assert len(docs) == 1
    _crlf(docs[0])
    sync_markdown(vault, state_dir=state)
    assert "para one\n\npara two" in docs[0].read_text(encoding="utf-8")


def test_managed_block_replacement_handles_crlf_prose(projection):
    vault, state = projection
    sync_markdown(vault, state_dir=state)
    note = vault / "notes" / "runs" / run_note_filename("run1")
    block = note.read_text(encoding="utf-8")
    note.write_text("preface\n\n" + block + "\nafterword\n", encoding="utf-8")
    _crlf(note)
    cli(
        "run", "update", "run1", "--purpose", "changed purpose",
        "--workspace-dir", state,
    )  # fmt: skip
    sync_markdown(vault, state_dir=state, force=True)
    raw = note.read_bytes()
    text = raw.decode("utf-8")
    assert text.startswith("preface\n") and text.endswith("afterword\n")
    assert "changed purpose" in text
    assert text.count(MANAGED_START) == 1 and b"\r" not in raw


# ---- projection paths are validated before anything is created or committed ----


def test_init_validates_projection_paths_before_creating_anything(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    state = tmp_path / "state"
    for option, value in (
        ("--notes-dir", "../escaped"),
        ("--docs-dir", "../escaped"),
        ("--index-path", "../../escaped.md"),
    ):
        result = cli(
            "init", "--workspace-dir", state, "--obsidian-root", vault,
            option, value, ok=False,
        )  # fmt: skip
        assert result.exit_code != 0, option
        assert not state.exists(), option
        assert not (tmp_path / "escaped").exists()
        assert not (tmp_path / "escaped.md").exists()
        assert not config_home().exists() or not list(config_home().glob("*.toml"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (vault / "notes").symlink_to(elsewhere, target_is_directory=True)
    result = cli("init", "--workspace-dir", state, "--obsidian-root", vault, ok=False)
    assert result.exit_code != 0 and not state.exists()
    assert list(elsewhere.iterdir()) == []


def test_init_store_refuses_escaping_dirs_before_mkdir(tmp_path):
    from expnote.db import init_store

    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError):
        init_store(
            root, state_dir=tmp_path / "state", notes_dir="../escaped", index_path="i"
        )
    assert not (tmp_path / "escaped").exists()


def _collection_count(state: Path) -> int:
    conn = sqlite3.connect(state / "expnote.sqlite")
    try:
        return conn.execute("SELECT COUNT(*) FROM collection_entries").fetchone()[0]
    finally:
        conn.close()


def test_collection_commands_refuse_bad_paths_before_committing(projection, tmp_path):
    vault, state = projection
    (vault / "inside").mkdir()
    (vault / "rv").mkdir()
    # a research vault registered after init, inside the projection root
    from tests.test_projection_guard import _register_research_vault

    _register_research_vault(vault / "rv")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (vault / "linked").symlink_to(elsewhere, target_is_directory=True)
    for bad in ("../escape.md", "linked/c.md", "rv/c.md"):
        for verb in ("add", "remove", "move"):
            extra = ["--position", "1"] if verb == "move" else []
            result = cli(
                "markdown", "table", verb, "run1", "--collection-path", bad,
                "--section", "S", *extra, "--workspace-dir", state, ok=False,
            )  # fmt: skip
            assert result.exit_code != 0, (verb, bad)
        assert _collection_count(state) == 0, bad
    assert list(elsewhere.iterdir()) == []
    assert not (tmp_path / "escape.md").exists()


def test_collection_diff_refuses_a_path_outside_the_root(projection, tmp_path):
    vault, state = projection
    outside = write(tmp_path / "outside.md", f"{MANAGED_START}\nx\n")
    result = cli(
        "markdown", "table", "diff", "--collection-path", "../outside.md",
        "--section", "S", "--workspace-dir", state, ok=False,
    )  # fmt: skip
    assert result.exit_code != 0
    assert outside.read_text(encoding="utf-8") == f"{MANAGED_START}\nx\n"


def test_projection_conflicts_never_reads_a_stored_path_outside_the_root(
    projection, tmp_path
):
    vault, state = projection
    write(tmp_path / "outside.md", f"{MANAGED_START}\nx\n")
    conn = sqlite3.connect(state / "expnote.sqlite")
    try:
        conn.execute(
            "INSERT INTO collection_entries(id, collection_path, section, run_id, "
            "position, created_at, updated_at) VALUES('e1', '../outside.md', 'S', "
            "'run1', 1, 't', 't')"
        )
        conn.commit()
    finally:
        conn.close()
    kinds = {c["kind"] for c in projection_conflicts(vault, state_dir=state)}
    assert "collection_path_refused" in kinds
    assert "collection_table_contains_auto_index" not in kinds


# ---- the research registry's shape and dangling links fail closed ----


def _registry_text(**overrides) -> str:
    fields = {
        "name": '"Demo"',
        "vault_id": '"v1"',
        "vault_root": '"{root}"',
        "vault_root_alternates": "[]",
        "project_dir": '"{root}/p"',
        "images_dir": '"{root}/i"',
        "profile_note": '"{root}/p/profile.md"',
        "workspaces": "[]",
    }
    fields.update(overrides)
    lines = ['[projects."mockid"]']
    lines += [f"{key} = {value}" for key, value in fields.items()]
    return "\n".join(lines) + "\n"


def test_registry_shape_is_validated(projection, tmp_path):
    vault, _ = projection
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    root = str(tmp_path / "rv")
    path.write_text(_registry_text().replace("{root}", root), encoding="utf-8")
    assert "mockid" in load_registry().projects  # a well-formed one loads
    for bad in (
        "projects = []\n",
        "projects = 3\n",
        'projects = { mockid = "text" }\n',
        _registry_text(vault_root='"relative/vault"').replace("{root}", root),
        _registry_text(vault_root="3").replace("{root}", root),
        _registry_text(vault_root_alternates='"x"').replace("{root}", root),
        _registry_text(workspaces='"x"').replace("{root}", root),
    ):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ResearchError) as error:
            load_registry()
        assert error.value.code == "REGISTRY_INVALID", bad
        with pytest.raises(ProjectionDisabled, match="registry"):
            research_vault_overlapping(vault)


def test_a_dangling_registry_symlink_is_not_a_missing_registry(projection, tmp_path):
    vault, state = projection
    registry_path().parent.mkdir(parents=True, exist_ok=True)
    registry_path().symlink_to(tmp_path / "nowhere.toml")
    assert not registry_path().exists() and registry_path().is_symlink()
    with pytest.raises(ResearchError) as error:
        load_registry()
    assert error.value.code == "REGISTRY_INVALID"
    with pytest.raises(ProjectionDisabled, match="registry"):
        research_vault_overlapping(vault)
    with pytest.raises(ProjectionDisabled, match="registry"):
        sync_markdown(vault, state_dir=state)


# ---- discussion topic folders ----


def test_scaffold_refuses_a_symlinked_topic_folder(tmp_path):
    topic = _imported_topic(tmp_path)
    moved = topic.parent / "toy-real"
    topic.rename(moved)
    outside = tmp_path / "outside-topic"
    shutil.copytree(moved, outside)
    topic.symlink_to(outside, target_is_directory=True)
    error = scaffold("12_summary.md", 2)["error"]
    assert error["code"] == "USAGE_BAD_PATH"
    assert not (outside / "12_summary.md").exists()
    # without --write the scaffold read refuses the linked folder as well
    result = invoke(
        "discuss", "summary", "scaffold", "--model", "m", "--dispatcher", "d", "--json"
    )
    assert result.exit_code != 0


def test_scaffold_report_reads_never_follow_symlinks(tmp_path):
    topic = _imported_topic(tmp_path)
    secret = write(tmp_path / "private" / "secret.md", "# Secret report\n\nprivate\n")
    reports = topic / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "20_leak.md").symlink_to(secret)
    result = invoke(
        "discuss", "summary", "scaffold", "--model", "m", "--dispatcher", "d", "--json"
    )
    body = json.loads(result.stdout)
    assert result.exit_code != 0, result.output
    assert body["error"]["code"] == "CONFLICT"
    assert "20_leak.md" in body["error"]["message"]
    assert "Secret report" not in result.stdout


def test_scaffold_write_maps_exclusive_create_failures(tmp_path, monkeypatch):
    topic = _imported_topic(tmp_path)
    real_open = os.open

    def racing_open(path, flags, *args, **kwargs):
        if str(path).endswith("race.md"):
            if flags & os.O_EXCL:
                write(Path(path), "someone else won the race")
                raise FileExistsError(17, "File exists", str(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", racing_open)
    assert scaffold("race.md", 5)["error"]["code"] == "CONFLICT"
    assert (topic / "race.md").read_text(encoding="utf-8") == (
        "someone else won the race"
    )

    def failing_open(path, flags, *args, **kwargs):
        if str(path).endswith("denied.md"):
            raise PermissionError(13, "Permission denied", str(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", failing_open)
    error = scaffold("denied.md", 5)["error"]
    assert error["code"] == "STORAGE_PATH" and "denied.md" in error["message"]


# ---- workspace pack: links, traversal errors, sidecars, destination ----


def _flat(output: str) -> str:
    return re.sub(r"[│╭╮╰╯─\s]+", " ", output)


def test_pack_refuses_a_hard_link_to_a_name_outside(source_workspace, tmp_path):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    outside = write(tmp_path / "outside.txt", "outside")
    os.link(outside, state / "inside-name.txt")  # one name inside the state dir
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and "hard link" in _flat(result.output)
    assert not archive_path.exists()


def test_pack_refuses_a_hard_linked_database(source_workspace, tmp_path):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    os.link(state / "expnote.sqlite", tmp_path / "second-name.sqlite")
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and "hard link" in _flat(result.output)
    assert not archive_path.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every directory")
def test_pack_fails_on_an_unreadable_subtree(source_workspace, tmp_path):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    hidden = state / "hidden"
    write(hidden / "data.txt", "x")
    hidden.chmod(0)
    try:
        result = cli(
            "workspace", "pack", archive_path, "--workspace-dir", state, ok=False
        )
    finally:
        hidden.chmod(0o700)
    assert result.exit_code != 0 and not archive_path.exists()
    assert "hidden" in _flat(result.output)


def test_pack_ignores_excluded_sidecars_that_vanish_mid_walk(
    source_workspace, tmp_path, monkeypatch
):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    real_walk = os.walk

    def walk(top, *args, **kwargs):
        for current, dirs, files in real_walk(top, *args, **kwargs):
            if Path(current) == state:  # listed, then gone before it is inspected
                files = [
                    *files,
                    "expnote.sqlite-wal",
                    "expnote.sqlite-shm",
                    "expnote.sqlite-journal",
                    "expnote.pre-collection-1.sqlite",
                    "x.bak",
                ]
            yield current, dirs, files

    monkeypatch.setattr(cli_module.os, "walk", walk)
    cli("workspace", "pack", archive_path, "--workspace-dir", state, "--json")
    assert "state/expnote.sqlite" in _members(archive_path)


def test_pack_snapshot_never_creates_a_missing_database(tmp_path):
    import typer

    missing = tmp_path / "gone.sqlite"
    with pytest.raises(typer.BadParameter):
        cli_module._snapshot_database(missing, tmp_path / "copy.sqlite")
    assert not missing.exists()


def test_pack_copies_files_from_verified_descriptors(source_workspace, tmp_path):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    note = write(state / "notes" / "keep.txt", "kept text")
    note.chmod(0o640)
    os.utime(note, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
    cli("workspace", "pack", archive_path, "--workspace-dir", state, "--json")
    with tarfile.open(archive_path, "r:gz") as archive:
        member = archive.getmember("state/notes/keep.txt")
        assert member.mode & 0o777 == 0o640
        assert member.mtime == 1_700_000_000
        assert archive.extractfile(member).read() == b"kept text"


def test_pack_refuses_a_file_swapped_for_a_symlink_after_listing(
    source_workspace, tmp_path, monkeypatch
):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    outside = write(tmp_path / "outside.txt", "outside")
    victim = write(state / "victim.txt", "inside")
    real_walk = os.walk

    def walk(top, *args, **kwargs):
        for item in real_walk(top, *args, **kwargs):
            if victim.exists() and not victim.is_symlink():
                victim.unlink()  # swapped after the listing, before the copy
                victim.symlink_to(outside)
            yield item

    monkeypatch.setattr(cli_module.os, "walk", walk)
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and not archive_path.exists()


def test_pack_destination_must_not_be_a_directory(source_workspace, tmp_path):
    state = source_workspace
    destination = tmp_path / "existing-dir"
    destination.mkdir()
    result = cli("workspace", "pack", destination, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and "directory" in _flat(result.output)
    assert list(destination.iterdir()) == []


def test_pack_replaces_an_existing_archive_atomically(
    source_workspace, tmp_path, monkeypatch
):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    archive_path.write_bytes(b"old")
    calls = []
    real_replace = os.replace

    def replace(src, dst, *args, **kwargs):
        calls.append((Path(dst).name, Path(src).name))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(cli_module.os, "replace", replace)
    cli("workspace", "pack", archive_path, "--workspace-dir", state, "--json")
    assert ("workspace.tar.gz", "workspace.tar.gz") in calls
    assert "state/expnote.sqlite" in _members(archive_path)


def test_pack_help_documents_the_exclusions():
    text = _flat(cli("workspace", "pack", "--help").output).lower()
    for word in ("wal", "-shm", "pre-migration", ".bak", "hard link", "symbolic link"):
        assert word in text, word


# ---- Phase 0 re-review regressions ----


def test_resolve_within_rejects_absolute_symlink_alias(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    write(root / "a.md", "hi")
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(PathGuardError):
        resolve_within(root, alias / "a.md")


def test_demo_remove_rejects_symlink_alias_workspace_marker(tmp_path):
    from expnote.research import demo
    from expnote.research.errors import ResearchError
    from expnote.workspace import data_home

    sample = tmp_path / "sample-demo"
    demo.materialize(sample)
    expected = (data_home() / "workspaces" / "ppo-runs").resolve()
    alias = tmp_path / "ws-alias"
    alias.symlink_to(expected, target_is_directory=True)
    marker_path = sample / demo.MARKER_FILE
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    marker["workspaceDir"] = str(alias)
    marker_path.write_text(json.dumps(marker), encoding="utf-8")
    with pytest.raises(ResearchError):
        demo.remove(sample)
    assert expected.is_dir() and sample.is_dir()


def test_run_media_serve_refuses_nested_workspace_subdir_as_state_dir():
    from expnote.run_media.serve import NotServable, locate
    from expnote.workspace import data_home

    nested = data_home() / "workspaces" / "ws1" / "nested"
    target = write(nested / "clip.png", "png")
    with pytest.raises(NotServable):
        locate(str(target), None, nested, state_dir=nested)


def test_pack_refuses_directory_named_expnote_sqlite_and_missing_db(
    source_workspace, tmp_path, monkeypatch
):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    db_file = state / "expnote.sqlite"
    db_file.unlink()
    db_file.mkdir()
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and not archive_path.exists()

    # Vanished database between pre-check and os.walk must also fail.
    db_file.rmdir()
    state2 = tmp_path / "state2"
    cli("init", "--workspace-dir", state2, "--json")
    real_walk = os.walk

    def walk_without_db(top, *args, **kwargs):
        for current, dirs, files in real_walk(top, *args, **kwargs):
            yield current, dirs, [f for f in files if f != "expnote.sqlite"]

    monkeypatch.setattr(cli_module.os, "walk", walk_without_db)
    result2 = cli(
        "workspace", "pack", archive_path, "--workspace-dir", state2, ok=False
    )
    assert result2.exit_code != 0 and not archive_path.exists()


def test_pack_refuses_database_swapped_for_symlink(
    source_workspace, tmp_path, monkeypatch
):
    state = source_workspace
    archive_path = tmp_path / "workspace.tar.gz"
    other = tmp_path / "other.sqlite"
    sqlite3.connect(other).close()
    real_snapshot = cli_module._snapshot_database

    def swap_before_snapshot(src, dst):
        src.unlink()
        src.symlink_to(other)
        return real_snapshot(src, dst)

    monkeypatch.setattr(cli_module, "_snapshot_database", swap_before_snapshot)
    result = cli("workspace", "pack", archive_path, "--workspace-dir", state, ok=False)
    assert result.exit_code != 0 and not archive_path.exists()


def test_init_store_refuses_escaping_index_path_and_vault_overlap(tmp_path):
    from expnote.db import init_store
    from expnote.workspace import ProjectionDisabled

    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError):
        init_store(
            root,
            state_dir=tmp_path / "state",
            notes_dir="notes",
            index_path="../escape.md",
        )
    assert not (tmp_path / "state").exists()

    vault = tmp_path / "research-vault"
    proj = vault / "proj"
    from expnote.research.newnote import profile_text

    write(proj / "profile.md", profile_text("mockid", "Mock"))
    (proj / "images").mkdir(parents=True, exist_ok=True)
    from expnote.research.registry import register_project

    register_project(
        vault_root=vault,
        project_dir=proj,
        images_dir=proj / "images",
        profile_note=proj / "profile.md",
        project_id="mockid",
    )
    with pytest.raises(ProjectionDisabled):
        init_store(
            vault,
            state_dir=tmp_path / "state-overlap",
            notes_dir="notes",
            index_path="index.md",
        )
    assert not (tmp_path / "state-overlap").exists()


def test_collection_preflight_refuses_file_as_parent_directory(projection):
    vault, state = projection
    write(vault / "blocker", "not a dir\n")
    result = cli(
        "markdown",
        "table",
        "add",
        "run1",
        "--collection-path",
        "blocker/table.md",
        "--section",
        "Runs",
        "--workspace-dir",
        state,
        ok=False,
    )
    assert result.exit_code != 0
    assert _collection_count(state) == 0


def test_projection_conflicts_checks_research_vault_overlap(projection, tmp_path):
    from expnote.markdown import projection_conflicts
    from expnote.research.registry import register_project

    vault, state = projection
    proj = vault / "proj"
    from expnote.research.newnote import profile_text

    write(proj / "profile.md", profile_text("mockid", "Mock"))
    (proj / "images").mkdir(parents=True, exist_ok=True)
    register_project(
        vault_root=vault,
        project_dir=proj,
        images_dir=proj / "images",
        profile_note=proj / "profile.md",
        project_id="mockid",
    )
    conn = sqlite3.connect(state / "expnote.sqlite")
    try:
        conn.execute(
            "INSERT INTO collection_entries"
            "(collection_path, section, run_id, position, created_at, updated_at) "
            "VALUES ('proj/table.md', 'Runs', 'run1', 1, "
            "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()
    conflicts = projection_conflicts(vault, state_dir=state)
    assert any(c["kind"] == "collection_path_refused" for c in conflicts)


def test_snapshot_and_index_ignore_symlinked_ops_directory(tmp_path):
    from expnote.research.registry import open_project, register_project
    from expnote.research.snapshot import scan_vault
    from expnote.research.view import open_view

    vault = tmp_path / "vault"
    proj = vault / "proj"
    from expnote.research.newnote import profile_text

    write(proj / "profile.md", profile_text("mockid", "Mock"))
    (proj / "images").mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-ops"
    deviation_content = (
        "---\ntype: deviation-log\n---\n"
        "| ID | Date | Experiment | Deviation | Impact on validity | Disposition "
        "| Related notes | Status | Found at |\n"
        "|---|---|---|---|---|---|---|---|---|\n"
        "| D-01 | 2026-01-01 | E1 | leak | high | open | - | open | s1 |\n"
    )
    write(outside / "deviations.md", deviation_content)
    (proj / "ops").symlink_to(outside, target_is_directory=True)
    register_project(
        vault_root=vault,
        project_dir=proj,
        images_dir=proj / "images",
        profile_note=proj / "profile.md",
        project_id="mockid",
    )
    ctx = open_project("mockid")
    snap_direct = scan_vault(ctx)
    assert snap_direct.deviations == {}
    with open_view("mockid") as view:
        assert view.snapshot.deviations == {}
    # Control check: the same file inside a real ops/ dir parses D-01.
    (proj / "ops").unlink()
    write(proj / "ops" / "deviations.md", deviation_content)
    assert "D-01" in scan_vault(ctx).deviations


def test_registry_fails_closed_on_permission_error_and_rejects_relative_alternate(
    tmp_path, monkeypatch
):
    from expnote.research import registry as reg_mod
    from expnote.research.errors import ResearchError

    def boom(_path):
        raise PermissionError("denied")

    with monkeypatch.context() as mp:
        mp.setattr(reg_mod.os, "lstat", boom)
        with pytest.raises(ResearchError) as exc:
            reg_mod.load_registry(tmp_path / "projects.toml")
        assert exc.value.code == "REGISTRY_INVALID"

    vault = tmp_path / "vault"
    proj = vault / "proj"
    from expnote.research.newnote import profile_text

    write(proj / "profile.md", profile_text("mockid", "Mock"))
    (proj / "images").mkdir(parents=True, exist_ok=True)
    with pytest.raises(ResearchError) as exc2:
        reg_mod.register_project(
            vault_root=vault,
            project_dir=proj,
            images_dir=proj / "images",
            profile_note=proj / "profile.md",
            project_id="mockid",
            alternates=["relative/alt"],
        )
    assert exc2.value.code == "USAGE_BAD_VALUE"
    assert reg_mod.load_registry().projects == {}


def test_validate_archive_rejects_duplicate_database_member(tmp_path):
    import typer

    archive_path = tmp_path / "dup-db.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        manifest = b"{}"
        m_info = tarfile.TarInfo("expnote-pack.json")
        m_info.size = len(manifest)
        archive.addfile(m_info, io.BytesIO(manifest))
        db_info = tarfile.TarInfo("state/expnote.sqlite")
        db_info.size = 0
        archive.addfile(db_info, io.BytesIO(b""))
        dir_info = tarfile.TarInfo("state/expnote.sqlite")
        dir_info.type = tarfile.DIRTYPE
        archive.addfile(dir_info)
    with tarfile.open(archive_path, "r:gz") as archive:
        with pytest.raises(typer.BadParameter):
            cli_module._validate_workspace_archive(archive)

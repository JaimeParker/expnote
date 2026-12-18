"""User-level media roots and the `run-media` CLI (contract 6.5)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from expnote.run_media import roots
from expnote.workspace import config_home
from tests.test_run_media_support import cli


@pytest.fixture
def area(tmp_path):
    base = tmp_path / "data" / "media"
    (base / "a").mkdir(parents=True)
    (base / "b").mkdir()
    return base


def config_file() -> Path:
    return config_home() / "run-media.json"


def audit() -> list[dict]:
    path = config_home() / "events.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_no_roots_by_default():
    assert roots.load_roots() == []
    assert json.loads(cli("run-media", "roots", "--json").output) == {"roots": []}


def test_add_writes_the_documented_file_atomically(area):
    root = roots.add_root(str(area / "a"))
    assert root == (area / "a").resolve()
    data = json.loads(config_file().read_text())
    assert data == {
        "kind": "expnote-run-media",
        "schema_version": 1,
        "roots": [str((area / "a").resolve())],
    }
    assert [
        p.name for p in config_file().parent.iterdir() if p.name.startswith("run-media")
    ] == ["run-media.json"]  # no temp file left behind
    assert roots.load_roots() == [(area / "a").resolve()]


def test_add_is_idempotent_and_roots_are_sorted(area):
    assert roots.add_root(str(area / "b")) is not None
    roots.add_root(str(area / "a"))
    roots.add_root(str(area / "a"))
    assert [p.name for p in roots.load_roots()] == ["a", "b"]


def test_remove(area):
    roots.add_root(str(area / "a"))
    roots.remove_root(str(area / "a"))
    assert roots.load_roots() == []
    with pytest.raises(roots.RootError):
        roots.remove_root(str(area / "a"))


def test_remove_works_after_the_directory_is_gone(area):
    roots.add_root(str(area / "a"))
    (area / "a").rmdir()
    roots.remove_root(str(area / "a"))
    assert roots.load_roots() == []


def test_a_root_must_be_an_existing_absolute_directory(area, tmp_path):
    for bad in ("relative/dir", "", str(area / "nope"), str(area / "a" / ".." / "zzz")):
        with pytest.raises(roots.RootError):
            roots.validate_root(bad)
    (area / "file.txt").write_text("x")
    with pytest.raises(roots.RootError):
        roots.validate_root(str(area / "file.txt"))
    with pytest.raises(roots.RootError):
        roots.validate_root("a\x00b")


def test_a_root_must_be_two_components_deep_and_not_the_home_directory(
    monkeypatch, tmp_path
):
    shallow = tmp_path.parents[len(tmp_path.parents) - 2]  # "/<one>"
    assert len(shallow.parts) == 2
    for bad in ("/", str(shallow)):
        with pytest.raises(roots.RootError):
            roots.validate_root(bad)
    # The home check, on a directory made for this test inside `tmp_path`.
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    assert roots.validate_root(str(fake_home)) == fake_home.resolve()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    with pytest.raises(roots.RootError, match="home"):
        roots.validate_root(str(fake_home))
    plain = tmp_path / "plain"
    plain.mkdir()
    assert roots.validate_root(str(plain)) == plain.resolve()


def test_a_root_cannot_be_config_home_or_under_it():
    home = config_home()
    (home / "inner").mkdir(parents=True)
    for bad in (home, home / "inner"):
        with pytest.raises(roots.RootError, match="config"):
            roots.validate_root(str(bad))


def test_a_symlinked_root_is_stored_resolved(area, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(area / "a", target_is_directory=True)
    assert roots.add_root(str(link)) == (area / "a").resolve()


def test_load_ignores_a_corrupt_or_foreign_file(area):
    config_home().mkdir(parents=True, exist_ok=True)
    config_file().write_text("{not json")
    assert roots.load_roots() == []
    config_file().write_text(json.dumps({"kind": "other", "roots": [str(area)]}))
    assert roots.load_roots() == []
    config_file().write_text(
        json.dumps(
            {
                "kind": "expnote-run-media",
                "schema_version": 1,
                "roots": [str(area / "a"), "relative", str(area / "gone"), 7, "/"],
            }
        )
    )
    assert roots.load_roots() == [(area / "a").resolve()]


def test_a_root_added_by_hand_under_config_home_is_ignored(area):
    inside = config_home() / "x"
    inside.mkdir(parents=True)
    config_file().write_text(
        json.dumps(
            {"kind": "expnote-run-media", "schema_version": 1, "roots": [str(inside)]}
        )
    )
    assert roots.load_roots() == []


# --- CLI ---------------------------------------------------------------------


def test_cli_add_list_remove_with_json_and_audit(area):
    first = json.loads(cli("run-media", "add-root", str(area / "a"), "--json").output)
    assert first == {
        "added": True,
        "path": str((area / "a").resolve()),
        "roots": [str((area / "a").resolve())],
    }
    again = json.loads(cli("run-media", "add-root", str(area / "a"), "--json").output)
    assert again["added"] is False
    cli("run-media", "add-root", str(area / "b"))
    listed = json.loads(cli("run-media", "roots", "--json").output)
    assert listed == {
        "roots": [str((area / "a").resolve()), str((area / "b").resolve())]
    }
    plain = cli("run-media", "roots").output.splitlines()
    assert plain == listed["roots"]
    removed = json.loads(
        cli("run-media", "remove-root", str(area / "a"), "--json").output
    )
    assert removed == {
        "path": str((area / "a").resolve()),
        "removed": True,
        "roots": [str((area / "b").resolve())],
    }
    events = audit()
    assert [e["type"] for e in events] == [
        "run-media.root.add",
        "run-media.root.add",
        "run-media.root.remove",
    ]  # the no-op add wrote nothing
    assert events[0]["payload"] == {
        "path": str((area / "a").resolve()),
        "roots": [str((area / "a").resolve())],
    }
    assert events[2]["payload"]["path"] == str((area / "a").resolve())
    assert all({"id", "ts", "type", "payload"} <= set(e) for e in events)


def test_cli_rejects_bad_roots_with_exit_2_and_writes_nothing(area):
    for args in (
        ["run-media", "add-root", "relative"],
        ["run-media", "add-root", str(area / "missing")],
        ["run-media", "add-root", "/"],
        ["run-media", "remove-root", str(area / "a")],
    ):
        result = cli(*args, ok=False)
        assert result.exit_code == 2, args
    assert not config_file().exists()
    assert audit() == []


def test_cli_roots_output_is_deterministic(area):
    cli("run-media", "add-root", str(area / "b"))
    cli("run-media", "add-root", str(area / "a"))
    assert (
        cli("run-media", "roots", "--json").output
        == cli("run-media", "roots", "--json").output
    )


def test_workspace_settings_cannot_add_roots(tmp_path):
    from tests.test_run_media_support import make_workspace

    ws = make_workspace(tmp_path)
    (ws.state / "run-media.json").write_text(
        json.dumps(
            {
                "kind": "expnote-run-media",
                "schema_version": 1,
                "roots": [str(ws.outside)],
            }
        )
    )
    (ws.outside / "s.png").write_bytes(b"x")
    ws.add_artifact("art", str(ws.outside / "s.png"))
    from tests.test_run_media_support import file_url

    assert ws.client().get(file_url("run-a", "art")).status_code == 404
    assert roots.load_roots() == []

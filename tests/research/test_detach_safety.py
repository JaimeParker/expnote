"""What must hold before a vault folder may be deleted, and after an accident."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
from pathlib import Path

import pytest
from test_detach import (  # noqa: F401
    EV,
    _apply,
    _detach,
    _locations,
    _state,
    _tty,
    dav,
    stored,
    user_gate,
    world,
)
from test_webdav_backup import PASSWORD, apply_cmd, remote_set
from typer.testing import CliRunner
from writekit import run

from expnote.cli import app
from expnote.research import backup, detach, detach_refs, webdav
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError
from expnote.research.registry import content_root, load_registry, open_project
from expnote.workspace import config_home, data_home


def _verify(world, folder, *args, code):  # noqa: F811
    found = run("project", "verify-vault", world["pid"], "--from", folder, *args)
    assert found["_exit"] == code, found
    return found.get("data") or found["error"]


def _bad(data):
    return {i["rel"]: i for i in data["items"] if i["state"] != "held"}


# ---- verify-vault proves something --------------------------------------------------


def test_a_file_is_never_compared_with_itself(world):  # noqa: F811
    folder, root = world["vault"] / "Study", content_root(world["pid"])
    _apply(world)
    kept = root / "Study"
    shutil.rmtree(kept / "ops")
    (kept / "ops").symlink_to(folder / "ops")
    (kept / "memo.md").unlink()
    os.link(folder / "memo.md", kept / "memo.md")
    bad = _bad(_verify(world, folder, code=1))
    assert set(bad) == {"memo.md", "ops/plot.svg", "ops/run data.csv"}
    assert all(i["state"] == "missing" and i["reason"] for i in bad.values())


@pytest.mark.parametrize("where", ["Study/ops", "elsewhere", "."])
def test_a_link_in_the_content_root_blocks_the_change(world, where):  # noqa: F811
    link = content_root(world["pid"]) / where
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(world["vault"] if where == "." else world["vault"] / "Study/ops")
    blockers = _detach(world, code=4)["summary"]["blockers"]
    assert any("symbolic link" in text for text in blockers), blockers


def test_verify_refuses_what_proves_nothing(world):  # noqa: F811
    vault = world["vault"]
    _apply(world)
    empty = vault / "Study" / "empty"
    empty.mkdir()
    error = _verify(world, empty, code=3)
    assert error["code"] == "VERIFY_NO_FILES" and str(empty) in error["message"]
    error = _verify(world, vault / "Notes", code=2)
    assert error["code"] == "VERIFY_OTHER_FOLDER" and "--any-folder" in str(error)
    assert _verify(world, vault / "Notes", "--any-folder", code=1)["counts"]["held"]
    assert _verify(world, vault / "Study" / "ops", code=0)["files"] == 2
    link = world["tmp"] / "link"
    link.symlink_to(vault / "Study")
    shown = CliRunner().invoke(
        app, ["project", "verify-vault", world["pid"], "--from", str(link)]
    )
    assert shown.exit_code == 0, shown.output
    assert shown.output.startswith(f"{vault / 'Study'}: ")


# ---- names --------------------------------------------------------------------------


def test_a_stored_name_that_only_a_case_insensitive_disk_accepts(
    world,  # noqa: F811
    monkeypatch,
):
    """On such a disk `Plot.svg` opens `plot.svg`; in the content root it would not."""
    vault, root = world["vault"], content_root(world["pid"])
    exact = detach_refs.is_file

    def insensitive(path):
        if exact(path):
            return True
        parent = Path(path).parent
        name = Path(path).name.casefold()
        return parent.is_dir() and name in {p.name.casefold() for p in parent.iterdir()}

    with AnnotationStore.open(world["pid"]) as store:
        store.meta_set("seen_file", "@vault/Study/ops/Plot.svg")
    assert not _detach(world, code=4)["summary"]["caseMismatch"]  # broken already
    monkeypatch.setattr(detach_refs, "is_file", insensitive)
    summary = _detach(world, code=4)["summary"]
    (item,) = summary["caseMismatch"]
    assert (item["written"], item["onDisk"]) == (
        "Study/ops/Plot.svg", "Study/ops/plot.svg",
    )  # fmt: skip
    assert summary["blockers"]
    plan = _apply(world, "--allow-case-mismatch")
    assert "--allow-case-mismatch" in plan["confirmCommand"]
    raw = (vault / "Study/ops/plot.svg").read_bytes()
    assert (root / "Study/ops/Plot.svg").read_bytes() == raw
    assert (root / "Study/ops/plot.svg").read_bytes() == raw


# ---- the old vault stays the user's -------------------------------------------------


def test_the_vault_it_left_is_no_place_to_write(world):  # noqa: F811
    from expnote.research import discussions

    inside = world["vault"] / "Notes" / "out"
    inside.mkdir()
    _apply(world)
    asked = run("methodology", "export-dir", "--set", str(inside), "--apply")
    assert asked["error"]["code"] == "USAGE_PATH_INSIDE_VAULT", asked
    asked = run("discuss", "root", "--set", str(inside), "--apply")
    assert asked["error"]["code"] == "USAGE_PATH_INSIDE_VAULT", asked
    context = open_project(world["pid"])
    with pytest.raises(ResearchError, match="inside the vault"):
        discussions.refuse_vault(context, inside / "x.md", "x")


def test_a_promoted_copy_is_still_known_as_promoted(world):  # noqa: F811
    from test_discussion_root import _closed_round_with_summary
    from test_discussions import command

    external = world["tmp"] / "discussion"
    external.mkdir()
    _closed_round_with_summary(world["tmp"], external)
    number = next(
        r["round"]
        for r in command("round", "list")["data"]["items"]
        if any(d["path"].endswith("02_summary.md") for d in r["documents"])
    )
    with AnnotationStore.open(world["pid"]) as store:
        doc = next(
            d["doc_id"]
            for d in store.rows("discussion_docs")
            if d["file_key"].endswith("02_summary.md")
        )

    def promote():
        done = CliRunner().invoke(
            app,
            ["discuss", "promote", "--round", str(number), "--doc", doc, "--apply",
             "--json"],
            input="promo\n",
        )
        assert done.exit_code == 0, done.output

    def keys():
        with AnnotationStore.open(world["pid"]) as store:
            return sorted(
                r[0]
                for r in store.conn.execute(
                    "SELECT key FROM meta WHERE key LIKE 'promote_sha256:%'"
                )
            )

    promote()
    before = keys()
    _apply(world)
    root = str(content_root(world["pid"]))
    assert keys() == sorted(k.replace(str(world["vault"]), root) for k in before)
    promote()
    _apply(world, "--undo")
    assert keys() == before
    promote()


# ---- undo, restore, interruption ----------------------------------------------------


def test_undo_waits_for_files_that_only_expnote_has(world):  # noqa: F811
    _apply(world)
    kept = content_root(world["pid"]) / "Study"
    (kept / "late.csv").write_text("later")
    (world["vault"] / "Study" / "memo.md").unlink()
    plan = _detach(world, "--undo", code=4)
    listed = {i["path"]: i for i in plan["summary"]["differentInVault"]}
    assert listed["Study/late.csv"]["writtenSinceDetach"]
    assert not listed["Study/memo.md"]["writtenSinceDetach"]
    assert plan["summary"]["blockers"]
    refused = _detach(
        world, "--undo", "--apply", "--expected-plan-hash", plan["planHash"], code=5
    )
    assert refused["code"] == "DETACH_BLOCKED"
    for name in ("late.csv", "memo.md"):
        shutil.copy(kept / name, world["vault"] / "Study" / name)
    _apply(world, "--undo")


def test_an_older_backup_is_repaired_after_it_is_restored(
    world,  # noqa: F811
    dav,  # noqa: F811
    user_gate,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setenv(webdav.ENV_PASSWORD, PASSWORD)
    remote_set(dav)
    assert apply_cmd("push")["_exit"] == 0
    _apply(world)
    rebased, before = _locations(world), _state(world)
    done = apply_cmd("pull", "--force")
    assert done["_exit"] == 0, done
    assert _locations(world) != rebased
    (warning,) = [w for w in done["warnings"] if w["code"] == "DETACH_REPAIR_NEEDED"]
    assert "expnote project detach" in warning["message"]
    plan = _apply(world)
    assert plan["action"] == "repair"
    assert _locations(world) == rebased and _state(world) == before
    assert _detach(world)["nothingToDo"]


def test_an_older_expnote_refuses_a_remote_with_content(
    world,  # noqa: F811
    dav,  # noqa: F811
    user_gate,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setenv(webdav.ENV_PASSWORD, PASSWORD)
    remote_set(dav)

    def version():
        _, client = backup.connect()
        return backup.fetch_manifest(client)[0]["schemaVersion"]

    assert apply_cmd("push", "--no-assets")["_exit"] == 0
    assert version() == 1  # nothing in it that an older one would not know
    _apply(world)
    assert apply_cmd("push", "--no-assets")["_exit"] == 0
    assert version() == 2  # a content root
    assert apply_cmd("push")["_exit"] == 0
    assert version() == 3  # the documents of the state folder
    _apply(world, "--undo")
    assert apply_cmd("push", "--no-assets")["_exit"] == 0
    assert version() == 3  # an earlier snapshot still has them
    monkeypatch.setattr(backup, "MATERIAL_SCHEMA", 2)
    refused = apply_cmd("prune", "--keep", "1")
    assert refused["error"]["code"] == "BACKUP_SCHEMA_TOO_NEW", refused


@pytest.mark.parametrize("undo", [False, True])
def test_an_interrupted_change_is_resumed(world, monkeypatch, undo):  # noqa: F811
    entry, cited = load_registry().projects[world["pid"]], _locations(world)
    flags = ("--undo",) if undo else ()
    if undo:
        _apply(world)

    def stop(*_):
        raise ResearchError("STOPPED", "as if the process had died here")

    plan = _detach(world, *flags, code=4)
    assert not plan["resuming"]
    with monkeypatch.context() as patch:
        patch.setattr(detach, "_bind", stop)
        run(
            "project", "detach", world["pid"], *flags, "--apply",
            "--expected-plan-hash", plan["planHash"],
        )  # fmt: skip
    other = () if undo else ("--undo",)
    assert _detach(world, *other, code=5)["code"] == "DETACH_INTERRUPTED"
    assert _detach(world, *flags, code=4)["resuming"]
    shown = CliRunner().invoke(app, ["project", "detach", world["pid"], *flags])
    assert "resuming" in shown.output
    _apply(world, *flags)
    if not undo:
        _apply(world, "--undo")
    assert load_registry().projects[world["pid"]] == entry
    assert _locations(world) == cited


# ---- other programs, and what the dry run says --------------------------------------


@pytest.mark.parametrize("kind", ["foreground", "detached"])
def test_a_running_web_server_stops_the_apply(world, kind):  # noqa: F811
    plan = _detach(world, code=4)
    lock = data_home() / ".expnote-web.lock"
    with lock.open("a+") as handle:
        if kind == "foreground":
            fcntl.flock(handle, fcntl.LOCK_SH)
        else:
            (data_home() / "web-servers.json").write_text(
                json.dumps({"8765": {"pid": os.getpid(), "port": 8765}})
            )
        refused = _detach(
            world, "--apply", "--expected-plan-hash", plan["planHash"], code=5
        )
        assert refused["code"] == "DETACH_SERVER_RUNNING"
        assert any(
            "web server" in n for n in _detach(world, code=4)["summary"]["notes"]
        )
    assert not load_registry().projects[world["pid"]].detached


def test_the_dry_run_names_what_the_change_does_not_reach(world):  # noqa: F811
    vault = world["vault"]
    data = vault / "Study" / "d\u00e4ta"
    data.mkdir()
    config_home().mkdir(parents=True, exist_ok=True)
    (config_home() / "external-roots.json").write_text(
        json.dumps({"roots": [{"id": "lab", "path": str(data)}]})
    )
    (config_home() / "run-media.json").write_text(
        json.dumps({"roots": [str(data).replace("/", "\\")]})
    )
    registry = load_registry()
    entry = registry.projects[world["pid"]]
    import dataclasses

    from expnote.research.registry import save_registry

    registry.projects["sibling"] = dataclasses.replace(
        entry, id="sibling", name="Sibling", workspaces=["shared-runs"]
    )
    save_registry(registry)
    summary = _detach(world, code=4)["summary"]
    where = {m["where"]: m for m in summary["otherMentions"]}
    assert where["external-roots.json"]["paths"] == [str(data)]
    assert where["run-media.json"]["paths"] == [str(data).replace("/", "\\")]
    notes = "\n".join(summary["notes"])
    assert "carrier" in notes and "sibling" in notes and "shared-runs" in notes


def test_a_copy_is_on_disk_before_it_is_trusted(tmp_path, monkeypatch):
    source, target = tmp_path / "a", tmp_path / "out" / "b"
    source.write_bytes(b"x")
    order = []
    monkeypatch.setattr(os, "fsync", lambda fd: order.append("fsync"))
    real = detach.sha_file
    monkeypatch.setattr(
        detach, "sha_file", lambda path: order.append("hash") or real(path)
    )
    replace = os.replace
    monkeypatch.setattr(os, "replace", lambda *a: order.append("rename") or replace(*a))
    detach._copy(source, target, real(source))
    assert order == ["fsync", "hash", "rename", "fsync"]
    assert target.read_bytes() == b"x"

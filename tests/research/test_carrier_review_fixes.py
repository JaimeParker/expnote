"""Carrier migration hardening: a vault with no store yet, interrupted retirement,
failed restore, tampered manifests, symlinks, renamed notes, archives, links and
partial migrations."""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from readkit import vault_id
from test_carrier_migration import (
    PID,
    PLAN_REL,
    _carrier,
    _db_rows,
    _interactive,
    _registered_world,
    _sha,
)
from writekit import registered_vault, run

from expnote.research import carrier_migrate as cm
from expnote.research import discuss_cli
from expnote.research.annotation_store import (
    TWO_STORE_BACKUP,
    TWO_STORE_MARKER,
    AnnotationStore,
    store_path,
)
from expnote.research.carriers import SqliteCarrier
from expnote.research.document_model import load_document
from expnote.research.errors import ResearchError
from expnote.research.index import index_path
from expnote.research.refs import resolve_ref
from expnote.research.registry import load_registry
from expnote.research.view import open_view
from expnote.research.writeback import project_state_dir


@pytest.fixture(autouse=True)
def _no_tty(monkeypatch):
    monkeypatch.setattr(discuss_cli, "_interactive", lambda: False)


def _apply(*args, monkeypatch, kinds=()):
    """dry run -> review -> apply the user's way (interactive, typed id)."""
    extra = ("--kind", ",".join(kinds)) if kinds else ()
    plan = _carrier("--to", "sqlite", *extra)
    assert plan["_exit"] == 4, plan
    _interactive(monkeypatch)
    done = _carrier(
        "--to", "sqlite", *extra, *args, "--apply", "--expected-plan-hash",
        plan["data"]["planHash"], input_text=f"{PID}\n",
    )  # fmt: skip
    _interactive(monkeypatch, False)
    return done


def _manifest(backup: str | Path) -> dict:
    return json.loads((Path(backup) / "manifest.json").read_text())


def _write_manifest(backup: str | Path, manifest: dict) -> None:
    (Path(backup) / "manifest.json").write_text(json.dumps(manifest, indent=2))


def _md(proj: Path) -> dict:
    return {p.relative_to(proj): p.read_bytes() for p in proj.rglob("*.md")}


def _fails():
    return [f for f in run("check")["data"]["findings"] if f["level"] == "FAIL"]


def _wipe_store():
    path = store_path(PID)
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    return path


# ---- (1) a vault with no annotations store ----------------------------------------


def test_roundtrip_from_a_vault_without_a_store(tmp_path, monkeypatch):
    root, proj = registered_vault(tmp_path)
    originals = _md(proj)
    path = _wipe_store()
    plan = _carrier("--to", "sqlite")
    assert plan["_exit"] == 4 and not path.exists()  # a dry run creates nothing
    done = _apply(monkeypatch=monkeypatch)
    assert done["_exit"] == 0, done
    manifest = _manifest(done["data"]["backup"])
    assert manifest["stores"]["annotations.sqlite"] == {"existed": False}
    assert path.is_file() and load_registry().projects[PID].carrier == "sqlite"
    _interactive(monkeypatch)
    restored = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert restored["_exit"] == 0, restored
    # The store the migration created is gone with its sidecars, as is its trace.
    assert not path.exists()
    assert not Path(f"{path}-wal").exists() and not Path(f"{path}-shm").exists()
    assert load_registry().projects[PID].carrier == "file"
    assert _md(proj) == originals
    assert not _fails()


# ---- (2) interrupted retirement, failed restore, tampering, symlinks ---------------


def _migrated(tmp_path, monkeypatch):
    root, proj, doc_id = _registered_world(tmp_path)
    done = _apply(monkeypatch=monkeypatch)
    assert done["_exit"] == 0, done
    return proj, done["data"]["backup"], doc_id


def test_interrupted_retirement_resumes(tmp_path, monkeypatch):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    originals = _md(proj)
    real = cm._move_verified
    moved = []

    def crash_after_one(source, target, sha):
        if moved:
            raise OSError("disk went away")
        real(source, target, sha)
        moved.append(source)

    monkeypatch.setattr(cm, "_move_verified", crash_after_one)
    _interactive(monkeypatch)
    failed = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert failed["_exit"] != 0
    manifest = _manifest(backup)
    assert manifest["phase"] == "retiring" and manifest["retirement"]
    assert sum(1 for f in manifest["files"] if f["retired"]) == 1
    # A second retire is refused to skip nothing: it finishes what is left.
    monkeypatch.setattr(cm, "_move_verified", real)
    resumed = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert resumed["_exit"] == 0, resumed
    manifest = _manifest(backup)
    assert manifest["phase"] == "retired"
    assert all(f["retired"] for f in manifest["files"])
    assert not (proj / PLAN_REL).exists()
    assert run("read", "PLAN-900A")["_exit"] == 0
    assert not _fails()
    # ...and restore brings every original back.
    assert _carrier("--restore", "--apply", input_text=f"{PID}\n")["_exit"] == 0
    assert _md(proj) == originals


def test_a_failed_restore_changes_nothing_and_can_be_retried(tmp_path, monkeypatch):
    proj, backup, doc_id = _migrated(tmp_path, monkeypatch)
    originals = _md(proj)
    _interactive(monkeypatch)
    assert _carrier("--retire-files", "--apply", input_text=f"{PID}\n")["_exit"] == 0
    # A different file now sits where a retired original must return: the restore
    # refuses up front, before touching the store, the registry or any file.
    squatter = proj / PLAN_REL
    squatter.write_text("someone else's file", encoding="utf-8")
    live_store = store_path(PID).read_bytes()
    refused = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "CARRIER_RESTORE_CONFLICT"
    assert store_path(PID).read_bytes() == live_store
    assert load_registry().projects[PID].carrier == "sqlite"
    assert _manifest(backup)["phase"] == "retired"
    assert squatter.read_text() == "someone else's file"
    # A crash in the middle leaves a durable `restoring` phase and a retry succeeds.
    squatter.unlink()
    real = cm._restore_registry

    def boom(*args, **kwargs):
        raise OSError("registry is read-only")

    monkeypatch.setattr(cm, "_restore_registry", boom)
    crashed = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert crashed["_exit"] != 0
    assert _manifest(backup)["phase"] == "restoring"
    monkeypatch.setattr(cm, "_restore_registry", real)
    retried = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert retried["_exit"] == 0, retried
    assert _manifest(backup)["phase"] == "restored"
    assert _md(proj) == originals
    assert load_registry().projects[PID].carrier == "file"
    assert _db_rows("SELECT COUNT(*) FROM annotations WHERE doc_id=?", (doc_id,)) == [
        (1,)
    ]


def _assert_untouched(proj, snapshot):
    assert store_path(PID).read_bytes() == snapshot["store"]
    assert load_registry().projects[PID].carrier == "sqlite"
    assert _md(proj) == snapshot["files"]


@pytest.mark.parametrize(
    "tamper",
    [
        "foreign-store",
        "store-checksum",
        "path-escape",
        "absolute-path",
        "file-checksum",
        "phase",
        "version",
        "empty-stores",
        "missing-store-key",
        "existed-flipped",
        "no-registry",
        "registry-corrupt",
        "registry-other-project",
        "extra-copy",
        "no-backup-id",
        "private-sibling",
    ],
)
def test_a_tampered_manifest_is_rejected_before_anything_changes(
    tmp_path, monkeypatch, tamper
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    manifest = _manifest(backup)
    victim = tmp_path / "victim.sqlite"
    victim.write_bytes(b"do not touch")
    vault_root = Path(load_registry().projects[PID].vault_root)
    private = vault_root / "Other" / "private.txt"
    if tamper == "foreign-store":
        manifest["stores"]["../../victim.sqlite"] = {"existed": False}
    elif tamper == "store-checksum":
        manifest["stores"]["annotations.sqlite"]["sha256"] = "0" * 64
    elif tamper == "path-escape":
        manifest["files"][0]["rel"] = "../../../outside.md"
    elif tamper == "absolute-path":
        manifest["files"][0]["rel"] = str(tmp_path / "outside.md")
    elif tamper == "file-checksum":
        manifest["files"][0]["sha256"] = "1" * 64
    elif tamper == "phase":
        manifest["phase"] = "hacked"
    elif tamper == "version":
        manifest["version"] = 1
    elif tamper == "empty-stores":
        manifest["stores"] = {}
    elif tamper == "missing-store-key":
        del manifest["stores"]["todos.sqlite"]
    elif tamper == "existed-flipped":
        # The backup holds the store; a manifest that says it did not exist would
        # have the restore DELETE the live one.
        manifest["stores"]["annotations.sqlite"] = {"existed": False}
    elif tamper == "no-registry":
        manifest["registry"] = {}
    elif tamper in ("registry-corrupt", "registry-other-project"):
        junk = b"not = = toml" if tamper == "registry-corrupt" else b'active = "x"\n'
        (Path(backup) / "projects.toml").write_bytes(junk)
        manifest["registry"]["sha256"] = _sha(junk)
    elif tamper == "extra-copy":
        stray = Path(backup) / "files" / "stray" / "extra.md"
        stray.parent.mkdir(parents=True)
        stray.write_bytes(b"not in the manifest")
    elif tamper == "no-backup-id":
        del manifest["backupId"]
    else:  # a file of a SIBLING folder of the shared vault, not of this project
        assert tamper == "private-sibling"
        private.parent.mkdir(parents=True)
        private.write_bytes(b"private")
        copy = Path(backup) / "files" / "Other" / "private.txt"
        copy.parent.mkdir(parents=True)
        copy.write_bytes(b"private")
        manifest["files"].append(
            {"rel": "Other/private.txt", "sha256": _sha(b"private"), "docId": None,
             "retired": True}
        )  # fmt: skip
    _write_manifest(backup, manifest)
    snapshot = {"store": store_path(PID).read_bytes(), "files": _md(proj)}
    _interactive(monkeypatch)
    for args in (("--restore",), ("--retire-files",)):
        body = _carrier(*args, "--apply", input_text=f"{PID}\n")
        assert body["_exit"] != 0, (tamper, body)
        assert body["error"]["code"] in (
            "CARRIER_BACKUP_INVALID",
            "CARRIER_PATH_REJECTED",
            "CARRIER_BACKUP_INACTIVE",
        ), (tamper, body)
    _assert_untouched(proj, snapshot)
    assert victim.read_bytes() == b"do not touch"
    assert not (tmp_path / "outside.md").exists()
    if tamper == "private-sibling":
        assert private.read_bytes() == b"private"


def test_a_symlinked_backup_member_is_rejected(tmp_path, monkeypatch):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    snapshot = {"store": store_path(PID).read_bytes(), "files": _md(proj)}
    evil = tmp_path / "evil.sqlite"
    shutil.copy(Path(backup) / "annotations.sqlite", evil)
    (Path(backup) / "annotations.sqlite").unlink()
    os.symlink(evil, Path(backup) / "annotations.sqlite")
    _interactive(monkeypatch)
    body = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert body["_exit"] == 5
    assert body["error"]["code"] in ("CARRIER_BACKUP_INVALID", "CARRIER_PATH_REJECTED")
    _assert_untouched(proj, snapshot)
    # A symlinked archived file is refused the same way.
    (Path(backup) / "annotations.sqlite").unlink()
    shutil.copy(evil, Path(backup) / "annotations.sqlite")
    first = Path(backup) / "files" / _manifest(backup)["files"][0]["rel"]
    real = first.read_bytes()
    first.unlink()
    os.symlink(tmp_path / "evil.sqlite", first)
    body = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert body["_exit"] != 0
    assert body["error"]["code"] in ("CARRIER_BACKUP_INVALID", "CARRIER_PATH_REJECTED")
    first.unlink()
    first.write_bytes(real)
    _assert_untouched(proj, snapshot)


@pytest.mark.parametrize("which", ["files", "retired", "retired-file", "backup-dir"])
def test_a_symlinked_backup_directory_or_archive_is_rejected(
    tmp_path, monkeypatch, which
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    _interactive(monkeypatch)
    assert _carrier("--retire-files", "--apply", input_text=f"{PID}\n")["_exit"] == 0
    snapshot = {"store": store_path(PID).read_bytes(), "files": _md(proj)}
    where = Path(backup)
    if which in ("files", "retired"):
        # `resolve_within` resolves its ROOT first: the link must be refused before
        # anything is read through it.
        moved = tmp_path / f"elsewhere-{which}"
        (where / which).rename(moved)
        os.symlink(moved, where / which)
    elif which == "retired-file":
        first = next(p for p in (where / "retired").rglob("*") if p.is_file())
        evil = tmp_path / "evil-archive"
        evil.write_bytes(first.read_bytes())
        first.unlink()
        os.symlink(evil, first)
    else:
        moved = tmp_path / "elsewhere-backup"
        where.rename(moved)
        os.symlink(moved, where)
    for args in (("--restore",), ("--retire-files",)):
        body = _carrier(
            *args, "--backup", where.name, "--apply", input_text=f"{PID}\n"
        )
        assert body["_exit"] != 0, (which, args, body)
        assert body["error"]["code"] in (
            "CARRIER_PATH_REJECTED",
            "CARRIER_BACKUP_INVALID",
        )
    _assert_untouched(proj, snapshot)


def test_retire_files_after_a_restore_is_rejected(tmp_path, monkeypatch):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    _interactive(monkeypatch)
    assert _carrier("--restore", "--apply", input_text=f"{PID}\n")["_exit"] == 0
    originals = _md(proj)
    body = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert body["_exit"] == 5
    assert body["error"]["code"] == "CARRIER_BACKUP_INACTIVE"
    assert _md(proj) == originals and (proj / PLAN_REL).is_file()
    assert _manifest(backup)["phase"] == "restored"


def test_a_retirement_that_moved_a_file_before_the_manifest_caught_up_restores(
    tmp_path, monkeypatch
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    originals = _md(proj)
    real = cm._move_verified

    def move_then_crash(source, target, sha):
        real(source, target, sha)  # the file is in the archive, the original gone
        raise OSError("power cut before the manifest was saved")

    monkeypatch.setattr(cm, "_move_verified", move_then_crash)
    _interactive(monkeypatch)
    failed = _carrier("--retire-files", "--apply", input_text=f"{PID}\n")
    assert failed["_exit"] != 0
    monkeypatch.setattr(cm, "_move_verified", real)
    manifest = _manifest(backup)
    assert manifest["phase"] == "retiring"
    assert not any(f["retired"] for f in manifest["files"])  # the manifest lagged
    assert len(_md(proj)) == len(originals) - 1  # ...but one file already moved
    # Restore finds the original missing, the archive holding it, and puts it back.
    restored = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert restored["_exit"] == 0, restored
    assert _md(proj) == originals
    assert _manifest(backup)["phase"] == "restored"
    assert not [p for p in (Path(backup) / "retired").rglob("*") if p.is_file()]


def test_a_restore_that_put_files_back_before_the_manifest_caught_up_is_retried(
    tmp_path, monkeypatch
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    originals = _md(proj)
    _interactive(monkeypatch)
    assert _carrier("--retire-files", "--apply", input_text=f"{PID}\n")["_exit"] == 0
    real = cm._save_manifest
    saves = []

    def crash_before_the_final_save(directory, manifest):
        saves.append(manifest["phase"])
        if len(saves) > 1:  # the first save is the durable `restoring` phase
            raise OSError("power cut before retired=false was saved")
        real(directory, manifest)

    monkeypatch.setattr(cm, "_save_manifest", crash_before_the_final_save)
    failed = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert failed["_exit"] != 0
    monkeypatch.setattr(cm, "_save_manifest", real)
    assert _md(proj) == originals  # the files are back...
    manifest = _manifest(backup)
    assert manifest["phase"] == "restoring"
    assert all(f["retired"] for f in manifest["files"])  # ...the manifest says not
    archive = Path(backup) / "retired"
    assert any(p.is_file() for p in archive.rglob("*"))  # copied, not moved
    shutil.rmtree(archive)  # even a vanished archive cannot block the retry
    retried = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert retried["_exit"] == 0, retried
    assert _md(proj) == originals
    assert _manifest(backup)["phase"] == "restored"
    assert not any(f["retired"] for f in _manifest(backup)["files"])
    assert load_registry().projects[PID].carrier == "file"


def test_fsync_path_raises_for_files_and_tolerates_unsupported_directories(
    tmp_path, monkeypatch
):
    target = tmp_path / "staged.sqlite"
    target.write_bytes(b"x")

    def failing(fd):
        raise OSError(errno.EIO, "I/O error")

    def unsupported(fd):
        raise OSError(errno.EINVAL, "not supported")

    monkeypatch.setattr(os, "fsync", failing)
    with pytest.raises(OSError):
        cm._fsync_path(target)
    with pytest.raises(OSError):
        cm._fsync_path(tmp_path)  # a directory failing for a real reason too
    monkeypatch.setattr(os, "fsync", unsupported)
    cm._fsync_path(tmp_path)  # a directory the filesystem cannot sync: fine
    with pytest.raises(OSError):
        cm._fsync_path(target)  # a regular file never is


def test_a_failed_fsync_of_a_staged_store_aborts_before_the_live_sidecars_go(
    tmp_path, monkeypatch
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    live = store_path(PID)
    wal, shm = Path(f"{live}-wal"), Path(f"{live}-shm")
    wal.write_bytes(b"live wal")
    shm.write_bytes(b"live shm")
    before = live.read_bytes()
    real = cm._fsync_path

    def failing(path):
        if ".restore-" in path.name:
            raise OSError(errno.EIO, "I/O error")
        real(path)

    monkeypatch.setattr(cm, "_fsync_path", failing)
    _interactive(monkeypatch)
    body = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert body["_exit"] != 0, body
    assert wal.read_bytes() == b"live wal" and shm.read_bytes() == b"live shm"
    assert live.read_bytes() == before  # the live store was never replaced
    assert not [p for p in live.parent.iterdir() if ".restore-" in p.name]
    assert load_registry().projects[PID].carrier == "sqlite"


def test_retiring_a_later_backup_after_an_earlier_one_was_restored_is_refused(
    tmp_path, monkeypatch
):
    root, proj, doc_id = _registered_world(tmp_path)
    originals = _md(proj)
    first = _apply(monkeypatch=monkeypatch, kinds=("plan",))
    second = _apply(monkeypatch=monkeypatch)
    older, newer = first["data"]["backup"], second["data"]["backup"]
    assert older != newer and _manifest(newer)["phase"] == "migrated"
    _interactive(monkeypatch)
    undone = _carrier("--restore", "--backup", older, "--apply", input_text=f"{PID}\n")
    assert undone["_exit"] == 0, undone  # the store is back before BOTH migrations
    assert _db_rows("SELECT COUNT(*) FROM discussion_docs WHERE carrier='sqlite'") == [
        (0,)
    ]
    # The later backup still says `migrated`, but the store no longer carries its
    # documents: retiring it would leave the originals' text nowhere.
    body = _carrier(
        "--retire-files", "--backup", newer, "--apply", input_text=f"{PID}\n"
    )
    assert body["_exit"] == 5
    assert body["error"]["code"] == "CARRIER_BACKUP_INACTIVE"
    assert _md(proj) == originals
    assert _manifest(newer)["phase"] == "migrated"


def test_a_pending_marker_is_cleared_only_by_the_backup_that_owns_it(
    tmp_path, monkeypatch
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    manifest = _manifest(backup)
    pending = project_state_dir(PID) / cm.PENDING
    # An unrelated, still-pending migration owns the marker.
    pending.write_text(
        json.dumps({"backup": "carrier-migrate-other", "backupId": "f" * 32})
    )
    _interactive(monkeypatch)
    refused = _carrier("--restore", "--apply", input_text=f"{PID}\n")
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "CARRIER_PENDING_OTHER_BACKUP"
    assert pending.is_file() and _manifest(backup)["phase"] == "migrated"
    # The owner's marker is cleared by its own restore.
    pending.write_text(json.dumps({"backup": Path(backup).name,
                                   "backupId": manifest["backupId"]}))  # fmt: skip
    assert _carrier("--restore", "--apply", input_text=f"{PID}\n")["_exit"] == 0
    assert not pending.exists()


# ---- (3) a pending two-store recovery marker stays put -----------------------------


def _index_dump(path):
    """What the index says (not its bytes: opening it may checkpoint)."""
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT rel, kind, carrier, sha256 FROM files ORDER BY rel"
            )
        ]


def _plant_recovery():
    state = project_state_dir(PID)
    marker, backup = state / TWO_STORE_MARKER, state / TWO_STORE_BACKUP
    marker.write_bytes(b'{"tx_id": "pending"}')
    backup.write_bytes(b"half a store")
    return marker, backup


def test_pending_recovery_survives_a_dry_run_and_the_read_paths(tmp_path):
    root, proj, _doc = _registered_world(tmp_path)
    marker, backup = _plant_recovery()
    seen = (marker.read_bytes(), backup.read_bytes())
    refused = _carrier("--to", "sqlite")
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "STORE_RECOVERY_PENDING"
    for args in (("--restore",), ("--retire-files",)):
        assert _carrier(*args)["error"]["code"] == "STORE_RECOVERY_PENDING"
    assert (marker.read_bytes(), backup.read_bytes()) == seen
    sha = _sha(b"anything")
    shown = run("revision", sha)
    assert shown["_exit"] == 5 and shown["error"]["code"] == "STORE_RECOVERY_PENDING"
    assert (marker.read_bytes(), backup.read_bytes()) == seen


def test_pending_recovery_survives_the_web_and_the_index(tmp_path):
    from fastapi.testclient import TestClient
    from readkit import invoke

    from expnote.research.web_routes import create_research_app

    pid = "demo-standalone"
    assert invoke("project", "init", pid, "--apply", "--json").exit_code == 0
    assert invoke("new", "plan", "--id", "PLAN-1", "--title", "P", "--apply",
                  "--json", "--project", pid).exit_code == 0  # fmt: skip
    state = project_state_dir(pid)
    (index,) = index_path(vault_id(pid)).parent.parent.glob("*/index.sqlite")
    index_before = _index_dump(index)
    marker, backup = state / TWO_STORE_MARKER, state / TWO_STORE_BACKUP
    marker.write_bytes(b'{"tx_id": "pending"}')
    backup.write_bytes(b"half a store")
    seen = (marker.read_bytes(), backup.read_bytes())
    # Index refresh fails closed and keeps the cache that is there.
    with pytest.raises(ResearchError) as caught:
        with open_view(pid):
            pass
    assert caught.value.code == "STORE_RECOVERY_PENDING"
    assert _index_dump(index) == index_before
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    response = client.get(f"/api/research/projects/{pid}/revision/{'0' * 64}")
    assert response.status_code == 409 or response.status_code >= 400
    assert "STORE_RECOVERY_PENDING" in response.text
    assert (marker.read_bytes(), backup.read_bytes()) == seen
    assert _index_dump(index) == index_before


# ---- (4) renamed notes, duplicate ids, archives, folder-qualified links ------------

LINKS = (
    "---\ntype: note\n---\n"
    "See [[plans/PLAN-900A--demo]] and [[evidence/EV--PLAN-900A 演示]].\n"
)


def _link_codes():
    findings = run("check")["data"]["findings"]
    return sorted(
        (f["code"], f.get("path", "")) for f in findings if "LINK" in f["code"]
    )


def test_renamed_annotated_note_keeps_its_document(tmp_path, monkeypatch):
    root, proj, doc_id = _registered_world(tmp_path)
    old = proj / PLAN_REL
    new = proj / "plans" / "PLAN-900A--renamed.md"
    old.rename(new)
    for path in proj.rglob("*.md"):  # a rename in Obsidian rewrites the links too
        text = path.read_text(encoding="utf-8")
        if "PLAN-900A--demo" in text:
            path.write_text(
                text.replace("PLAN-900A--demo", "PLAN-900A--renamed"), "utf-8"
            )
        os.utime(path, (1, 1))
    dry = _carrier("--to", "sqlite")
    assert dry["_exit"] == 4, dry
    actions = {
        d["slug"]: (d["action"], d.get("docId")) for d in dry["data"]["documents"]
    }
    assert actions["PLAN-900A--renamed"] == ("relink", doc_id)
    done = _apply(monkeypatch=monkeypatch)
    assert done["_exit"] == 0, done
    row = _db_rows(
        "SELECT carrier, slug, file_key, note_uid FROM discussion_docs WHERE doc_id=?",
        (doc_id,),
    )[0]
    assert row[0] == "sqlite" and row[1] == "PLAN-900A--renamed"
    assert row[2].endswith("plans/PLAN-900A--renamed.md")
    assert _db_rows("SELECT COUNT(*) FROM annotations WHERE doc_id=?", (doc_id,)) == [
        (1,)
    ]
    assert run("read", "PLAN-900A")["_exit"] == 0
    assert not _fails()


def test_duplicate_note_ids_are_never_guessed(tmp_path):
    from expnote.research.carrier_migrate import _row_for

    rows = [
        {"doc_id": "DOC-0001", "note_uid": "PLAN-X", "file_key": "a.md",
         "doc_kind": "plan", "carrier": "file"},
        {"doc_id": "DOC-0002", "note_uid": "PLAN-X", "file_key": "b.md",
         "doc_kind": "plan", "carrier": "file"},
    ]  # fmt: skip
    with pytest.raises(ResearchError) as caught:
        _row_for(rows, "plan", "c.md", "PLAN-X", "c.md")
    assert caught.value.code == "CARRIER_AMBIGUOUS_IDENTITY"
    # uid -> one doc, path -> another: conflicting, not resolved by order.
    with pytest.raises(ResearchError) as caught:
        _row_for(
            rows[:1] + [dict(rows[1], note_uid="PLAN-Y")],
            "plan",
            "b.md",
            "PLAN-X",
            "b.md",
        )
    assert caught.value.code == "CARRIER_CONFLICTING_IDENTITY"
    # A path no one registered, with a unique unknown id, is a new document.
    assert _row_for(rows, "plan", "z.md", "PLAN-Z", "z.md") is None


def test_two_notes_with_one_registered_id_are_refused(tmp_path):
    root, proj, doc_id = _registered_world(tmp_path)
    old = proj / PLAN_REL
    text = old.read_bytes()
    old.unlink()
    for name in ("PLAN-900A--one.md", "PLAN-900A--two.md"):
        (proj / "plans" / name).write_bytes(text)
        os.utime(proj / "plans" / name, (1, 1))
    body = _carrier("--to", "sqlite")
    assert body["_exit"] == 5, body
    assert body["error"]["code"] in (
        "CARRIER_CHECK_FAILS",
        "CARRIER_DUPLICATE_MAPPING",
        "CARRIER_AMBIGUOUS_IDENTITY",
    )
    assert _db_rows(
        "SELECT carrier FROM discussion_docs WHERE doc_id=?", (doc_id,)
    ) == [("file",)]


def test_archived_notes_and_qualified_links_survive(tmp_path, monkeypatch):
    root, proj, doc_id = _registered_world(tmp_path)
    archived = proj / "plans" / "归档" / "PLAN-900A 旧稿.md"
    archived.parent.mkdir()
    archived.write_text(
        (proj / PLAN_REL).read_text().replace("status: closed", "status: draft"),
        encoding="utf-8",
    )
    (proj / "theory").mkdir(exist_ok=True)
    (proj / "theory" / "links.md").write_text(LINKS, encoding="utf-8")
    for path in (archived, proj / "theory" / "links.md"):
        os.utime(path, (1, 1))
    before_links = _link_codes()
    assert not _fails()
    resolved_before = _resolved_links("links.md")
    # The note's two qualified wiki links resolve to real notes before the move.
    assert len(resolved_before) == 2
    assert all(target is not None for _, target in resolved_before), resolved_before
    with open_view(PID) as view:
        archived_before = sorted(
            n.rel for n in view.snapshot.notes if view.snapshot.is_archived(n)
        )
    assert archived_before and all("归档" in rel for rel in archived_before)
    done = _apply(monkeypatch=monkeypatch)
    assert done["_exit"] == 0, done
    with open_view(PID) as view:
        carried = [n for n in view.snapshot.notes if n.carrier == "sqlite"]
        # The archived draft is still archived, though its text now lives in SQLite.
        archived_after = sorted(n.stem for n in carried if view.snapshot.is_archived(n))
        assert archived_after == ["PLAN-900A 旧稿"]
        # The live plan page is still the non-archived one.
        live = view.snapshot.plan_page("PLAN-900A")
        assert not view.snapshot.is_archived(live)
        # An archived plan is classified by the folder it was read from: it is a
        # note page, never the plan's own page.
        old = next(n for n in carried if n.stem == "PLAN-900A 旧稿")
        archived_href = resolve_ref(view, old.doc_id).href
        assert archived_href.startswith(f"#/p/{PID}/note/"), archived_href
        assert resolve_ref(view, live.doc_id).href == f"#/p/{PID}/plan/PLAN-900A"
    # Folder-qualified links still resolve to the same notes.
    assert _link_codes() == before_links
    resolved_after = _resolved_links("links.md")
    assert all(target is not None for _, target in resolved_after), resolved_after
    assert resolved_after == resolved_before  # the same notes, by their own paths
    assert not _fails()


def _resolved_links(name: str) -> list[tuple[str, str | None]]:
    """(link target, path of the note it resolves to) for the links of `name`."""
    with open_view(PID) as view:
        return [
            (r[0], r[1])
            for r in view.conn.execute(
                "SELECT l.target, COALESCE(t.logical_rel, t.rel) FROM links l "
                "JOIN files s ON s.id = l.src_file_id "
                "LEFT JOIN files t ON t.id = l.resolved_file_id "
                "WHERE s.rel LIKE ? ORDER BY l.line, l.id",
                (f"%{name}",),
            )
        ]


def test_a_doc_id_resolves_inside_its_own_project_of_a_shared_vault(
    tmp_path, monkeypatch
):
    """Two projects of one vault each have a `DOC-0001`: the index lists both
    (`<project>/@docs/DOC-0001.md`), and a project's `DOC-0001` is its own."""
    from minivault import IMAGES_REL, PLAN, PROFILE_FIXTURE
    from readkit import register
    from writekit import age_tree

    root, proj, _doc = _registered_world(tmp_path)
    second = root / "Second"
    (second / "plans").mkdir(parents=True)
    note = second / "second project profile.md"  # note names are unique per vault
    note.write_text(
        PROFILE_FIXTURE.read_text(encoding="utf-8").replace(
            'project_id: "mockid"', 'project_id: "second"'
        ),
        encoding="utf-8",
    )
    (second / "plans" / "PLAN-901--second.md").write_text(
        PLAN.replace("PLAN-900A", "PLAN-901"), encoding="utf-8"
    )
    register(root, second, "--id", "second", "--profile-note", str(note),
             "--quiet-window-seconds", "0")  # fmt: skip
    assert IMAGES_REL  # both projects share the vault's images folder
    age_tree(root)
    assert not _fails()
    assert _apply(monkeypatch=monkeypatch)["_exit"] == 0  # mockid's DOC-0001 is carried
    with open_view("second") as view:  # `second`'s own DOC-0001, born in its store
        assert view.context.entry.vault_id == load_registry().projects[PID].vault_id
        with AnnotationStore.open("second") as store, store.transaction():
            SqliteCarrier(store, actor="cli").create(
                kind="plan", slug="PLAN-902--born", title="Born in second",
                data=b"---\ntype: plan\nid: PLAN-902\n---\n# Born\n",
                note_uid="PLAN-902",
            )  # fmt: skip
    with open_view("second") as view:
        theirs = resolve_ref(view, "DOC-0001").href
        assert theirs.startswith("#/p/second/"), theirs
        assert "PLAN-900A" not in theirs and "PLAN-902" in theirs
    with open_view(PID) as view:
        ours = resolve_ref(view, "DOC-0001").href
        assert ours == f"#/p/{PID}/plan/PLAN-900A"


# ---- (5) partial migration, writes, then completing it -----------------------------


def test_partial_migration_keeps_carrier_file_until_every_kind_moved(
    tmp_path, monkeypatch
):
    root, proj, doc_id = _registered_world(tmp_path)
    first = _apply(monkeypatch=monkeypatch, kinds=("plan",))
    assert first["_exit"] == 0, first
    assert first["data"]["carrier"] == "file"  # not every eligible kind moved
    assert load_registry().projects[PID].carrier == "file"
    assert {d["kind"] for d in first["data"]["documents"]} == {"plan"}
    # Writes go to the carried plan (SQLite) and the still-file evidence (Markdown).
    with open_view(PID) as view:
        plan = load_document(view, "plan", "PLAN-900A")
        text = plan.note.text + "\nA line written after the first migration.\n"
        with AnnotationStore.open(PID) as store, store.transaction():
            plan.write_body(
                store, text, expected_sha256=plan.body_sha256(), actor="cli",
                source="publish",
            )  # fmt: skip
    evidence = proj / "evidence" / "EV--PLAN-900A 演示.md"
    edited = evidence.read_bytes() + b"\nEdited after the first migration.\n"
    evidence.write_bytes(edited)  # a user edit of the still file-backed evidence
    os.utime(evidence, (1, 1))
    assert run("read", "PLAN-900A")["_exit"] == 0
    assert (proj / PLAN_REL).read_bytes()  # the original file is still there
    # Finish the job: the remaining kinds move and the carrier flips.
    second = _apply(monkeypatch=monkeypatch)
    assert second["_exit"] == 0, second
    assert second["data"]["carrier"] == "sqlite"
    assert {d["kind"] for d in second["data"]["documents"]} == {"evidence", "result"}
    assert load_registry().projects[PID].carrier == "sqlite"
    expected = len(first["data"]["documents"]) + len(second["data"]["documents"])
    assert expected >= 3
    heads = _db_rows(
        "SELECT carrier, COUNT(*) FROM discussion_docs WHERE topic_id IS NULL "
        "GROUP BY carrier"
    )
    assert heads == [("sqlite", expected)]  # every planned document, exactly once
    assert evidence.read_bytes() == edited  # the file stays, byte for byte
    # The migrated evidence is the EDITED text, not the one the project started with.
    (stored,) = [
        d for d in second["data"]["documents"] if d["slug"] == "EV--PLAN-900A 演示"
    ]
    assert stored["sha256"] == _sha(edited)
    with AnnotationStore.open(PID) as store:
        assert SqliteCarrier(store).read(stored["docId"]) == edited
    # The post-migration plan edit is still the plan's head.
    with open_view(PID) as view:
        assert (
            "after the first migration"
            in load_document(view, "plan", "PLAN-900A").note.text
        )
    assert not _fails()


def test_the_plan_hash_is_bound_to_whether_the_run_flips_the_carrier(tmp_path):
    from expnote.research.registry import open_project

    _registered_world(tmp_path)
    context = open_project(PID)
    partial = cm.compute_plan(context, ["plan"], False)
    whole = cm.compute_plan(context, list(cm.ALL_KINDS), False)
    assert partial.payload["completes"] is False and partial.full is False
    assert whole.payload["completes"] is True and whole.full is True
    # Everything else equal, a plan that flips the carrier is a different plan.
    flipped = dataclasses.replace(
        partial, payload={**partial.payload, "completes": True}
    )
    assert flipped.hash != partial.hash
    dry = _carrier("--to", "sqlite", "--kind", "plan")
    assert dry["data"]["completes"] is False
    assert dry["data"]["planHash"] == partial.hash


# ---- (11) a physical @docs file never collides with a virtual row ------------------


def test_a_physical_docs_file_is_rejected_at_preflight(tmp_path):
    root, proj, _doc = _registered_world(tmp_path)
    clash = proj / "@docs" / "DOC-0001.md"
    clash.parent.mkdir()
    clash.write_text("# not a carried doc\n", encoding="utf-8")
    os.utime(clash, (1, 1))
    body = _carrier("--to", "sqlite")
    assert body["_exit"] == 5
    assert body["error"]["code"] == "CARRIER_VIRTUAL_COLLISION"
    assert load_registry().projects[PID].carrier == "file"
    assert _db_rows("SELECT COUNT(*) FROM discussion_docs WHERE carrier='sqlite'") == [
        (0,)
    ]


def test_a_physical_docs_file_beside_a_virtual_document_is_a_collision(
    tmp_path, monkeypatch
):
    proj, backup, _doc = _migrated(tmp_path, monkeypatch)
    carried = _db_rows(
        "SELECT doc_id FROM discussion_docs WHERE carrier='sqlite' "
        "AND topic_id IS NULL ORDER BY doc_id"
    )
    assert carried[0] == ("DOC-0001",)
    clash = proj / "@docs" / "DOC-0001.md"
    clash.parent.mkdir()
    clash.write_text("# a file where the store lists a document\n", encoding="utf-8")
    os.utime(clash, (1, 1))
    with pytest.raises(ResearchError) as caught:  # seen BEFORE the walk hides it
        with open_view(PID):
            pass
    assert caught.value.code == "CARRIER_VIRTUAL_COLLISION"
    body = run("check")
    assert body["_exit"] == 5 and body["error"]["code"] == "CARRIER_VIRTUAL_COLLISION"
    assert clash.read_text(encoding="utf-8").startswith("# a file where")  # untouched
    clash.unlink()
    with open_view(PID):  # fine again once it is moved out of the way
        pass


def test_reindex_full_keeps_the_index_while_a_partial_migration_waits_for_recovery(
    tmp_path, monkeypatch
):
    root, proj, doc_id = _registered_world(tmp_path)
    first = _apply(monkeypatch=monkeypatch, kinds=("plan",))
    assert first["data"]["carrier"] == "file"  # partly migrated: carrier stays file
    (index,) = index_path(vault_id(PID)).parent.parent.glob("*/index.sqlite")
    with open_view(PID):  # an index that lists the carried plan
        pass
    before = _index_dump(index)
    assert any(row[2] == "sqlite" for row in before)
    marker, backup = _plant_recovery()
    seen = (marker.read_bytes(), backup.read_bytes())
    refused = run("reindex", "--full")
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "STORE_RECOVERY_PENDING"
    # `--full` must not have deleted the cache that is the only record of the
    # carried document, nor touched the recovery files.
    assert _index_dump(index) == before
    assert (marker.read_bytes(), backup.read_bytes()) == seen
    plain = run("reindex")
    assert plain["_exit"] == 5 and plain["error"]["code"] == "STORE_RECOVERY_PENDING"
    assert _index_dump(index) == before


def test_a_carried_document_without_its_text_is_a_damaged_store(
    tmp_path, monkeypatch
):
    from expnote.research.carriers import carried_docs

    proj, backup, doc_id = _migrated(tmp_path, monkeypatch)
    assert any(d.doc_id == doc_id for d in carried_docs(PID))
    (sha,) = _db_rows(
        "SELECT current_sha256 FROM discussion_docs WHERE doc_id=?", (doc_id,)
    )[0]
    conn = sqlite3.connect(store_path(PID))
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        for (trigger,) in conn.execute(  # the damage the store's own guards forbid
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='doc_texts'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{trigger}"')
        conn.execute("DELETE FROM doc_texts WHERE sha256=?", (sha,))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ResearchError) as caught:  # never silently listed as gone
        carried_docs(PID)
    assert caught.value.code == "DOC_STORE_DAMAGED"
    assert caught.value.details["docId"] == doc_id
    body = run("reindex")
    assert body["_exit"] == 6 and body["error"]["code"] == "DOC_STORE_DAMAGED"
    shown = run("read", "PLAN-900A")
    assert shown["_exit"] == 6 and shown["error"]["code"] == "DOC_STORE_DAMAGED"


# ---- plan hash and adopt: nothing slips in between the dry run and the apply -------


def test_the_expected_plan_hash_is_checked_even_for_an_empty_plan(
    tmp_path, monkeypatch
):
    _migrated(tmp_path, monkeypatch)
    _interactive(monkeypatch)
    stale = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", "0" * 64,
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert stale["_exit"] == 5 and stale["error"]["code"] == "CONFLICT"


def test_a_change_after_the_dry_run_blocks_the_apply(tmp_path, monkeypatch):
    root, proj, doc_id = _registered_world(tmp_path)
    plan = _carrier("--to", "sqlite")["data"]["planHash"]
    # A registered document gets a new head version after the review...
    with AnnotationStore.open(PID) as store, store.transaction():
        head = store.get("discussion_docs", doc_id)["current_sha256"]
        text = b"a head that is not the file"
        store.conn.execute(
            "INSERT OR IGNORE INTO doc_texts(sha256, body, size, stored_at) "
            "VALUES (?,?,?,'2026-12-01T00:00:00Z')", (_sha(text), text, len(text))
        )  # fmt: skip
        store.add_version(
            doc_id, expected_version=head, sha256=_sha(text), source="publish",
            author_type="user",
        )  # fmt: skip
    _interactive(monkeypatch)
    moved = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", plan,
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert moved["_exit"] == 5 and moved["error"]["code"] == "CONFLICT", moved
    assert load_registry().projects[PID].carrier == "file"
    # ...and so does an edited note, even one the plan did not look at twice.
    fresh = _carrier("--to", "sqlite")["data"]["planHash"]
    note = proj / PLAN_REL
    note.write_text(note.read_text(encoding="utf-8") + "\nlate edit\n", "utf-8")
    os.utime(note, (1, 1))
    edited = _carrier(
        "--to", "sqlite", "--apply", "--expected-plan-hash", fresh,
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert edited["_exit"] == 5, edited
    assert load_registry().projects[PID].carrier == "file"
    assert _db_rows("SELECT COUNT(*) FROM discussion_docs WHERE carrier='sqlite'") == [
        (0,)
    ]


def test_adopt_refuses_a_stale_head_and_an_already_carried_doc(tmp_path):
    from expnote.research.carriers import SqliteCarrier

    root, proj, doc_id = _registered_world(tmp_path)
    with AnnotationStore.open(PID) as store:
        carrier = SqliteCarrier(store, actor="cli")
        head = store.get("discussion_docs", doc_id)["current_sha256"]
        with store.transaction(), pytest.raises(ResearchError) as stale:
            carrier.adopt(
                doc_id, b"new text", expected_sha256="f" * 64,
                file_key="plans/x.md", slug="x", title="x", note_uid=None,
                source_rel="plans/x.md",
            )  # fmt: skip
        assert stale.value.code == "CONFLICT" and stale.value.exit_code == 5
        with store.transaction():
            carrier.adopt(
                doc_id, b"new text", expected_sha256=head, file_key="plans/x.md",
                slug="x", title="x", note_uid=None, source_rel="plans/x.md",
            )  # fmt: skip
        row = store.get("discussion_docs", doc_id)
        assert row["carrier"] == "sqlite" and row["slug"] == "x"
        with store.transaction(), pytest.raises(ResearchError) as again:
            carrier.adopt(
                doc_id, b"newer", expected_sha256=row["current_sha256"],
                file_key="plans/x.md", slug="x", title="x", note_uid=None,
                source_rel="plans/x.md",
            )  # fmt: skip
        assert again.value.exit_code == 5


# ---- final Phase 2 Codex verification fixes (6 regression tests) -------------------


def test_retire_rejects_reused_doc_id_and_damaged_stored_text(tmp_path, monkeypatch):
    root, proj, _doc = _registered_world(tmp_path)
    # 1. Migrate plan into A, evidence into B.
    res_a = _apply(monkeypatch=monkeypatch, kinds=("plan",))
    assert res_a["_exit"] == 0, res_a
    backup_a = Path(res_a["data"]["backup"])
    res_b = _apply(monkeypatch=monkeypatch, kinds=("ev",))
    assert res_b["_exit"] == 0, res_b
    backup_b = Path(res_b["data"]["backup"])
    # 2. Restore A (returns store to pre-A state).
    _interactive(monkeypatch)
    restored = _carrier(
        "--restore", "--backup", backup_a.name, "--apply", input_text=f"{PID}\n"
    )
    assert restored["_exit"] == 0, restored
    # 3. Migrate plan + result (result reuses DOC-0002 previously assigned to evidence).
    res_c = _apply(monkeypatch=monkeypatch, kinds=("plan", "res"))
    assert res_c["_exit"] == 0, res_c
    # 4. Retiring B MUST be rejected because DOC-0002 now belongs to the result!
    _interactive(monkeypatch)
    refused = _carrier(
        "--retire-files", "--backup", backup_b.name, "--apply",
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "CARRIER_BACKUP_INACTIVE"
    assert (proj / "evidence" / "EV--PLAN-900A 演示.md").is_file()
    # 5. Also verify retiring C fails when a carried doc's stored text is missing.
    backup_c = Path(res_c["data"]["backup"])
    c_doc = res_c["data"]["documents"][0]["docId"]
    (sha,) = _db_rows(
        "SELECT current_sha256 FROM discussion_docs WHERE doc_id=?", (c_doc,)
    )[0]
    conn = sqlite3.connect(store_path(PID))
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        for (trig,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='doc_texts'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{trig}"')
        conn.execute("DELETE FROM doc_texts WHERE sha256=?", (sha,))
        conn.commit()
    finally:
        conn.close()
    _interactive(monkeypatch)
    damaged = _carrier(
        "--retire-files", "--backup", backup_c.name, "--apply",
        input_text=f"{PID}\n",
    )  # fmt: skip
    assert damaged["_exit"] == 5
    assert damaged["error"]["code"] == "CARRIER_BACKUP_INACTIVE"


def test_restore_finishes_stranded_pending_marker_after_restored_phase(
    tmp_path, monkeypatch
):
    proj, backup_raw, _doc = _migrated(tmp_path, monkeypatch)
    backup = Path(backup_raw)
    _interactive(monkeypatch)
    restored = _carrier(
        "--restore", "--backup", backup.name, "--apply", input_text=f"{PID}\n"
    )
    assert restored["_exit"] == 0, restored
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["phase"] == "restored"
    # Simulate a crash right after persisting phase="restored" before unlinking
    # the owning pending marker.
    pending = cm._pending_path(PID)
    pending.write_text(
        json.dumps({"backup": backup.name, "backupId": manifest["backupId"]}),
        encoding="utf-8",
    )
    _interactive(monkeypatch)
    cleanup = _carrier(
        "--restore", "--backup", backup.name, "--apply", input_text=f"{PID}\n"
    )
    assert cleanup["_exit"] == 0, cleanup
    assert not pending.exists()
    # Once the marker is cleared, restoring the already-restored backup is inactive.
    _interactive(monkeypatch)
    again = _carrier(
        "--restore", "--backup", backup.name, "--apply", input_text=f"{PID}\n"
    )
    assert again["_exit"] == 5 and again["error"]["code"] == "CARRIER_BACKUP_INACTIVE"


def test_restore_rejects_backed_up_registry_with_outside_project_dir(
    tmp_path, monkeypatch
):
    proj, backup_raw, _doc = _migrated(tmp_path, monkeypatch)
    backup = Path(backup_raw)
    manifest_path = backup / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    reg_copy = backup / cm.REGISTRY_COPY
    text = reg_copy.read_text(encoding="utf-8")
    import re

    outside = tmp_path / "outside"
    outside.mkdir()
    tampered = re.sub(
        r"^project_dir = .*$",
        f'project_dir = "{outside.as_posix()}"',
        text,
        flags=re.M,
    )
    assert tampered != text
    reg_copy.write_text(tampered, encoding="utf-8")
    manifest["registry"]["sha256"] = _sha(reg_copy.read_bytes())
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _interactive(monkeypatch)
    refused = _carrier(
        "--restore", "--backup", backup.name, "--apply", input_text=f"{PID}\n"
    )
    assert refused["_exit"] == 5
    assert refused["error"]["code"] == "CARRIER_BACKUP_INVALID"


def test_corrupt_layout_journals_and_pending_carrier_guard_restore_layout(
    tmp_path, monkeypatch
):
    from expnote.research.layout import restore_layout

    root, proj, _doc = _registered_world(tmp_path)
    journal_path = cm._state_dir(PID) / "migration" / "split-backup" / "journal.json"
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    for bad in (
        {"stores": None},
        {"stores": {"decisions.sqlite": "not-a-sha"}},
        {"state": "interrupted", "stores": {"decisions.sqlite": "a" * 64}},
        {"stores": {"unexpected.sqlite": "a" * 64}},
    ):
        journal_path.write_text(json.dumps(bad), encoding="utf-8")
        assert cm._layout_migration_pending(PID) is True, bad
    journal_path.write_text(
        json.dumps(
            {
                "state": "complete",
                "vault": str(root),
                "sources": {},
                "targets": {},
                "stores": {"decisions.sqlite": "a" * 64},
            }
        ),
        encoding="utf-8",
    )
    assert cm._layout_migration_pending(PID) is False
    # Also verify restore_layout refuses a pending carrier marker even when no
    # documents have been committed yet.
    from expnote.research.registry import registry_path

    (journal_path.parent / "registry.toml").write_bytes(registry_path().read_bytes())
    pending = cm._pending_path(PID)
    pending.write_text(json.dumps({"backup": "x", "backupId": "b1"}), encoding="utf-8")
    with pytest.raises(ResearchError) as caught:
        restore_layout(PID, apply=False)
    assert caught.value.code == "MIGRATION_CARRIER_ACTIVE"


def test_carried_docs_and_texts_report_doc_store_damaged_for_corrupt_body(
    tmp_path, monkeypatch
):
    from expnote.research.carriers import carried_docs, carried_texts

    _proj, _backup, doc_id = _migrated(tmp_path, monkeypatch)
    (sha,) = _db_rows(
        "SELECT current_sha256 FROM discussion_docs WHERE doc_id=?", (doc_id,)
    )[0]
    conn = sqlite3.connect(store_path(PID))
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        for (trig,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='doc_texts'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{trig}"')
        conn.execute("UPDATE doc_texts SET body=? WHERE sha256=?", (b"corrupt", sha))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(ResearchError) as err1:
        carried_docs(PID)
    assert err1.value.code == "DOC_STORE_DAMAGED"
    with pytest.raises(ResearchError) as err2:
        carried_texts(PID, [doc_id])
    assert err2.value.code == "DOC_STORE_DAMAGED"

"""`expnote project detach` and `expnote project verify-vault`."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

import pytest
from test_plan_ids import EV, _client, _publish, _register, stored  # noqa: F401
from test_split_carrier_migration import (  # noqa: F401, E501
    PLAN,
    _edit_carried,
    _receipts_fresh,
    _tty,
)
from test_webdav_backup import (  # noqa: F401
    PASSWORD,
    apply_cmd,
    dav,
    machine,
    remote_set,
    user_gate,
)
from writekit import run

from expnote.research import backup_content, detach, webdav
from expnote.research.annotation_store import AnnotationStore
from expnote.research.errors import ResearchError
from expnote.research.registry import content_root, load_registry
from expnote.research.view import open_view
from expnote.research.workflow import read_state
from expnote.research.writeback import project_state_dir
from expnote.workspace import research_vault_overlapping

OUTSIDE = ["Media/photo.png", "Notes/Cited.md", "Notes/Idea.md", "Notes/sketch.png"]


def _tree(root):
    return {
        p.relative_to(root).as_posix(): (
            hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns,
        )
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.name.endswith(("-shm", "-wal", ".lock"))
    }  # fmt: skip


def _bytes(root):
    return {rel: sha for rel, (sha, _) in _tree(root).items()}


@pytest.fixture
def world(stored):  # noqa: F811
    """The stored project with a reviewed evidence page whose text leads to files in
    and outside the project folder, and a store that names the vault by its path."""
    project = stored["project"]
    vault = project.parent
    for rel, body in {
        "Study/memo.md": "# Memo\n\n[[Idea]], ![[photo.png]], ![x](ops/plot.svg)\n",
        "Study/ops/plot.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>",
        "Study/ops/run data.csv": "step,return\n1,2\n",
        "Study/.hidden/state.bin": "\x00\x01",
        "Notes/Idea.md": "# Idea\n\n![[sketch.png]] and [[Far]]\n",
        "Notes/Far.md": "# Far\n",
        "Notes/sketch.png": "a sketch",
        "Notes/Cited.md": "# Cited\n",
        "Media/photo.png": "a photo",
        "Other/unused.md": "# Unused\n",
    }.items():
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        (vault / rel).write_text(body)
    os.utime(vault / "Study/memo.md", ns=(10**18, 10**18))
    images = stored["state"] / "images"
    images.mkdir(exist_ok=True)
    (images / "curve.png").write_bytes(b"the curve")
    _publish(stored, EV, "curve.png")
    with open_view() as view:
        slug = next(n.stem for n in view.snapshot.notes if n.type == "evidence")
    links = "\n[[memo]] [[Idea|the idea]] ![[photo.png]] [[Nowhere at all]]\n"
    _edit_carried(stored["pid"], slug, lambda text: text + links)
    _register(stored, EV)
    said = ("--authorization", "Use this label")
    assert run(
        "ev", "label", "set", EV, "--row", "...", "--value", "Value=x", *said, "--apply"
    )["_exit"] == 0  # fmt: skip
    _register(stored, EV)
    assert run("ev", "label", "commit", EV, *said, "--apply")["_exit"] == 0
    with AnnotationStore.open(stored["pid"]) as store:
        store.meta_set("export_dir", str(vault / "Export"))
        store.meta_set("domain_note", "/somewhere/else")
    sources = [
        {"kind": "markdown", "target": str(vault / "Notes" / "Cited.md")},
        {"kind": "obsidian", "target": "Notes/Cited", "vaultRoot": str(vault)},
    ]
    made = run(
        "methodology", "finding", "add", "--statement", "It holds.", "--grade", "toy",
        *(a for s in sources for a in ("--source", json.dumps(s))),
        "--agent", "test-model", "--apply",
    )  # fmt: skip
    assert made["_exit"] == 0, made
    return {**stored, "vault": vault, "sources": made["data"]["finding"]["sources"]}


def _detach(world, *args, code=0):
    found = run("project", "detach", world["pid"], *args)
    assert found["_exit"] == code, found
    return found.get("data") or found["error"]


def _apply(world, *args):
    plan = _detach(world, *args, code=4)
    assert not plan["summary"]["blockers"], plan["summary"]["blockers"]
    _detach(world, *args, "--apply", "--expected-plan-hash", plan["planHash"])
    return plan


def _state(world):
    """Everything about the pages that must not depend on where the vault is."""
    _, get = _client(world)
    pages = get(f"ev/{EV}")["ev"]
    check = run("check")["data"]
    plan = json.dumps(get(f"plans/{PLAN}"))
    for root in (world["vault"], content_root(world["pid"])):
        plan = plan.replace(str(root), "<root>")
    with AnnotationStore.open(world["pid"]) as store:
        keys = [
            (r["doc_id"], r["file_key"], r["current_sha256"])
            for r in store.rows("discussion_docs")
        ]
    return {
        "html": pages["html"],
        "figures": pages["figureUrls"],
        "changed": pages["sourceChanged"],
        "label": pages["labelState"],
        "plan": plan,
        "fresh": _receipts_fresh(world["exec"]),
        "check": check["findings"],
        "gates": run("plan", "advance", PLAN, "--to", "readout"),
        "keys": keys,
        "flow": read_state(world["pid"]),
    }


def _locations(world):
    with AnnotationStore.open(world["pid"]) as store:
        return [r[0] for r in store.conn.execute("SELECT location FROM source_refs")]


def _meta(world):
    with AnnotationStore.open(world["pid"]) as store:
        return store.meta_get("export_dir"), store.meta_get("domain_note")


def test_the_dry_run_lists_what_would_happen_and_writes_nothing(world):
    vault, state = world["vault"], project_state_dir(world["pid"])
    run("check")  # builds the index
    before = _tree(vault), _tree(state)
    first, second = _detach(world, code=4), _detach(world, code=4)
    assert first == second
    assert (_tree(vault), _tree(state)) == before
    assert not content_root(world["pid"]).exists()

    summary = first["summary"]
    assert summary["blockers"] == [] and summary["alreadyCopied"] == 0
    assert [f["path"] for f in summary["outsideFiles"]] == OUTSIDE
    inside = [p for p in _tree(vault) if p.startswith("Study/")]
    assert summary["files"] == len(inside) + len(OUTSIDE)
    assert summary["linksOfOutsideNotesNotCopied"] == {"Notes/Idea.md": 1}
    lost = {(u["page"], u["reference"]) for u in summary["unresolved"]}
    assert {reference for _, reference in lost} == {"Nowhere at all"}
    assert summary["noLongerIndexed"] == {"notes": 2, "otherFiles": 0}
    registry = summary["registry"]
    assert registry["before"]["vault_root"] == str(vault)
    assert registry["after"]["project_dir"] == f"{content_root(world['pid'])}/Study"
    changed = {p["key"]: p["after"] for p in summary["storedPaths"]}
    assert changed["export_dir"] == f"{content_root(world['pid'])}/Export"
    assert changed["domain_note"] is None  # another place: listed, left alone

    refused = _detach(world, "--apply", "--expected-plan-hash", "0" * 64, code=5)
    assert refused["code"] == "CONFLICT"
    assert _detach(world, "--apply", code=2)["code"] == "USAGE_MISSING_OPTION"
    assert not content_root(world["pid"]).exists()


def test_a_project_works_without_the_vault_it_left(world):
    vault, pid = world["vault"], world["pid"]
    before, files = _state(world), _tree(vault)
    assert before["fresh"] == [True]
    _apply(world)

    root = content_root(pid)
    copied = {p: v for p, v in files.items() if p.startswith("Study/") or p in OUTSIDE}
    assert _tree(root) == copied  # bytes and times, hidden files too
    assert _tree(vault) == files
    entry = load_registry().projects[pid]
    assert entry.detached and entry.former_vault_roots == [str(vault)]
    assert (entry.layout, entry.carrier) == ("split", "sqlite")
    assert _meta(world) == (f"{root}/Export", "/somewhere/else")

    shutil.rmtree(vault)
    assert _state(world) == before
    client, get = _client(world)
    base = f"/api/research/projects/{pid}"
    assert "note/Idea" in get("note/memo")["html"]
    assert "sketch.png" in get("note/Idea")["html"]
    for name in ("photo.png", "sketch.png", "ops/plot.svg"):
        assert client.get(f"{base}/image/{name}").status_code == 200, name
    shown = run("project", "show", pid)["data"]
    assert shown["detached"] and shown["absContentRoot"] == str(root)
    (listed,) = run("project", "list")["data"]["projects"]
    assert listed["vaultOk"] and listed["detached"]
    doctor = run("doctor")["data"]["checks"]
    assert not [c for c in doctor if "vault" in c["message"].lower()]
    settings = client.get("/api/research/settings-info", params={"project": pid})
    rows = settings.json()["data"]["project"]["rows"]
    assert "contentRoot" in {row["id"] for row in rows}
    # A cited file is read where expnote keeps it; its page still offers it.
    for source in world["sources"]:
        checked = run(
            "methodology", "source", "check", str(source["ref"]), "--agent",
            "test-model", "--apply",
        )  # fmt: skip
        assert checked["data"]["check"] == "ok", checked
        assert checked["data"]["source"]["url"] == source["url"]
    (markdown,) = [s for s in world["sources"] if s["kind"] == "markdown"]
    page = client.get(f"{base}/methodology/sources/{markdown['ref']}/view")
    assert page.status_code == 200 and "Cited" in page.text
    # Work goes on: a page is written, published and registered.
    images = world["state"] / "images"
    (images / "later.png").write_bytes(b"another curve")
    _publish(world, EV, "later.png")
    _register(world, EV)
    assert not vault.exists()

    moved = run("project", "storage", pid, "--ev", "research")
    assert moved["_exit"] == 2 and moved["error"]["code"] == "PROJECT_DETACHED"
    assert run("project", "storage", pid)["_exit"] == 0
    assert _detach(world)["nothingToDo"]
    gone = _detach(world, "--undo", code=5)
    assert gone["code"] == "DETACH_VAULT_GONE"
    shutil.move(root, root.with_name("elsewhere"))
    assert run("check")["error"]["code"] == "CONTENT_UNAVAILABLE"


def test_undo_binds_the_old_folder_again(world):
    vault = world["vault"]
    before, entry = _state(world), load_registry().projects[world["pid"]]
    cited = _locations(world)
    files = _tree(vault)
    _apply(world)
    assert all(str(content_root(world["pid"])) in path for path in _locations(world))
    assert research_vault_overlapping(vault / "Other") == str(vault)  # still the user's
    late = content_root(world["pid"]) / "Study" / "ops" / "plot.svg"
    copied = late.read_text()
    late.write_text("written after the copy")

    plan = _apply(world, "--undo")
    assert plan["summary"]["differentInVault"] == [
        {"path": "Study/ops/plot.svg", "state": "differs", "writtenSinceDetach": True}
    ]
    assert load_registry().projects[world["pid"]] == entry
    assert _meta(world) == (str(vault / "Export"), "/somewhere/else")
    assert _state(world) == before and _tree(vault) == files
    assert _locations(world) == cited
    late.write_text(copied)
    # The copy is still there: a second detach copies nothing again.
    summary = _apply(world)["summary"]
    assert summary["alreadyCopied"] == summary["files"]


def test_an_interrupted_apply_leaves_the_vault_bound_and_can_be_repeated(
    world, monkeypatch
):
    before, cited = _state(world), _locations(world)
    entry = load_registry().projects[world["pid"]]

    def stop(*_):
        raise ResearchError("STOPPED", "as if the process had died here")

    plan = _detach(world, code=4)
    with monkeypatch.context() as patch:
        patch.setattr(detach, "_bind", stop)
        failed = run(
            "project", "detach", world["pid"], "--apply", "--expected-plan-hash",
            plan["planHash"],
        )  # fmt: skip
        assert failed["error"]["code"] == "STOPPED"
    assert load_registry().projects[world["pid"]] == entry
    assert _state(world) == before
    summary = _apply(world)["summary"]
    assert summary["alreadyCopied"] == summary["files"]
    assert _state(world) == before
    _apply(world, "--undo")
    assert _locations(world) == cited and _state(world) == before
    # A pull does not take a project out of a vault that this machine can reach.
    item = {
        "id": entry.id, "name": entry.name, "workspaces": [], "carrier": "sqlite",
        "content": {
            "projectDir": "Study", "evidenceInVault": True, "resultsInVault": True,
        },
    }  # fmt: skip
    warnings = []
    assert backup_content.register(item, entry, warnings) is None
    assert [w["code"] for w in warnings] == ["PROJECT_STILL_IN_VAULT"]


def test_a_file_in_the_way_stops_the_change(world):
    target = content_root(world["pid"]) / "Study" / "memo.md"
    target.parent.mkdir(parents=True)
    target.write_text("something else")
    plan = _detach(world, code=4)
    assert [b for b in plan["summary"]["blockers"] if str(target) in b]
    refused = _detach(
        world, "--apply", "--expected-plan-hash", plan["planHash"], code=5
    )
    assert refused["code"] == "DETACH_BLOCKED"
    assert target.read_text() == "something else"
    assert not load_registry().projects[world["pid"]].detached


def test_verify_vault_proves_that_every_file_is_held(world):
    vault, pid = world["vault"], world["pid"]
    folder = vault / "Study"

    def verify(source, code):
        before = _tree(source) if source.is_dir() else None
        flags = () if source.is_relative_to(folder) else ("--any-folder",)
        found = run("project", "verify-vault", pid, "--from", source, *flags)
        assert found["_exit"] == code, found
        assert before is None or _tree(source) == before
        return found.get("data") or found["error"]

    assert verify(folder, 5)["code"] == "PROJECT_NOT_DETACHED"
    _apply(world)
    held = verify(folder, 0)
    assert held["allHeld"] and held["counts"]["held"] == held["files"] > 4
    copy = world["tmp"] / "a copy"
    shutil.copytree(folder, copy)
    assert verify(copy, 0)["allHeld"]
    assert verify(vault / "Notes", 1)["counts"] == {
        "held": 3, "differs": 0, "missing": 1,
    }  # fmt: skip

    (folder / "memo.md").write_text("edited after the copy")
    (folder / "ops" / "new.csv").write_text("1")
    (folder / "link.md").symlink_to(folder / "memo.md")
    found = verify(folder, 1)
    states = {i["rel"]: i for i in found["items"] if i["state"] != "held"}
    assert {rel: i["state"] for rel, i in states.items()} == {
        "memo.md": "differs", "ops/new.csv": "missing", "link.md": "missing",
    }  # fmt: skip
    changed = states["memo.md"]
    assert changed["sha256"] != changed["heldSha256"] and changed["heldModifiedAt"]
    assert found["byExtension"]["missing"][".csv"]["files"] == 1
    assert verify(content_root(pid) / "Study", 2)["code"] == "USAGE_BAD_VALUE"
    shutil.rmtree(folder)
    assert "does not exist" in verify(folder, 3)["message"]


def test_the_whole_way_out_of_the_vault(world):
    """`attach adopt`, `project detach`, the project folder deleted, a copy restored."""
    pid, folder = world["pid"], world["vault"] / "Study"
    reviewed = read_state(pid)
    backup = world["tmp"] / "own copy"
    shutil.copytree(folder, backup)

    dry = run("attach", "adopt", pid)
    adopted = run(
        "attach", "adopt", pid, "--apply", "--expected-plan-hash",
        dry["data"]["planHash"],
    )  # fmt: skip
    assert adopted["_exit"] == 0, adopted
    before = _state(world)
    revisions = [p.stem for p in (world["state"] / "revisions").glob("*.md")]

    def shown():
        """Every page and revision with its pictures, as bytes."""
        client, get = _client(world)
        texts = [get(f"ev/{EV}")["ev"]["html"], get("note/memo")["html"]]
        texts += [get(f"revision/{sha}")["html"] for sha in revisions]
        urls = [re.findall(r'<img[^>]*src="([^"]+)"', text) for text in texts]
        bodies = [client.get(u.replace("&amp;", "&")) for us in urls for u in us]
        assert {r.status_code for r in bodies} == {200}
        return texts, [r.content for r in bodies]

    assert revisions
    pages = shown()
    assert {b"the curve", b"a photo"} <= set(pages[1])
    summary = _apply(world)["summary"]
    assert {u["reference"] for u in summary["unresolved"]} == {"Nowhere at all"}
    shutil.rmtree(folder)

    assert shown() == pages
    assert _state(world) == before
    assert before["fresh"] == [True] and read_state(pid) == reviewed
    assert any(state.get("reviewedEvidence") for state in reviewed[0].values())
    checked = run("attach", "verify", pid)
    assert checked["_exit"] == 0 and checked["data"]["checked"] >= 2
    gone = run("project", "verify-vault", pid, "--from", folder)
    assert gone["_exit"] == 3 and "does not exist" in gone["error"]["message"]
    shutil.copytree(backup, folder)
    held = run("project", "verify-vault", pid, "--from", folder)
    assert held["_exit"] == 0 and held["data"]["allHeld"]


def test_a_reference_is_what_the_page_shows(world):
    """The scan reads a text as its renderer does: every way to write an image, nothing
    in code, and texts that are only kept by their hash."""
    vault = world["vault"]
    for name in ("one.png", "two.png", "code.png", "kept.png", "data.csv", "meta.md"):
        (vault / "Media" / name).write_text(name)
    (vault / "Study" / "refs.md").write_text(
        '---\nabout: "[[meta]]"\n---\n# Refs\n\n![one][a] ![[two.png]] '
        "[data](../Media/data.csv)\n`![[code.png]]`\n\n[a]: ../Media/one.png\n"
    )
    (world["state"] / "revisions" / f"{'a' * 64}.md").write_text("![[kept.png]]\n")
    found = {f["path"] for f in _detach(world, code=4)["summary"]["outsideFiles"]}
    new = {"one.png", "two.png", "kept.png", "data.csv", "meta.md"}
    assert found == {*OUTSIDE, *(f"Media/{name}" for name in new)}


def test_a_backup_brings_the_content_root_to_another_machine(
    world,
    dav,  # noqa: F811
    user_gate,  # noqa: F811
    monkeypatch,
):
    pid, tmp = world["pid"], world["tmp"]
    _apply(world)
    shutil.rmtree(world["vault"])
    monkeypatch.setenv(webdav.ENV_PASSWORD, PASSWORD)
    remote_set(dav)
    files = _bytes(content_root(pid))
    page = _client(world)[1](f"ev/{EV}")["ev"]
    assert apply_cmd("push")["_exit"] == 0
    assert run("backup", "status")["data"]["state"] == "in-sync"
    late = content_root(pid) / "Study" / "late.csv"
    late.write_text("1")
    assert run("backup", "status")["data"]["state"] == "ahead"
    assert apply_cmd("push", "--no-assets")["_exit"] == 0

    machine(tmp, monkeypatch, "B")
    remote_set(dav)
    # A snapshot without the files cannot make the project usable, and says so.
    bare = apply_cmd("pull")
    assert "CONTENT_MISSING" in {w["code"] for w in bare["warnings"]}
    assert pid not in load_registry().projects
    planned = run("backup", "pull", "--rev", "1", "--force")["data"]["projects"]
    assert [p["action"] for p in planned] == ["register"]
    done = apply_cmd("pull", "--rev", "1", "--force")
    assert done["_exit"] == 0 and done["data"]["registered"] == [pid], done
    assert done["data"]["contentFilesRestored"] == len(files)
    assert _bytes(content_root(pid)) == files
    assert load_registry().projects[pid].detached
    assert run("backup", "status")["data"]["local"]["dirty"] is False
    assert _client(world)[1](f"ev/{EV}")["ev"]["html"] == page["html"]
    # A pull makes the folder what the snapshot says; the rest is moved aside.
    (content_root(pid) / "Study" / "memo.md").write_text("changed here")
    (content_root(pid) / "Study" / "local.csv").write_text("only here")
    again = apply_cmd("pull", "--rev", "1", "--force")
    assert again["data"]["contentFilesRestored"] == 1
    assert _bytes(content_root(pid)) == files
    aside = Path(again["data"]["preBackup"])
    assert [p.read_text() for p in aside.rglob("local.csv")] == ["only here"]
    assert apply_cmd("push", "--force")["_exit"] == 0  # an older revision, again
    assert apply_cmd("prune", "--keep", "1")["_exit"] == 0
    shutil.rmtree(content_root(pid))
    last = apply_cmd("pull", "--force")
    assert last["_exit"] == 0 and _bytes(content_root(pid)) == files
    # The stores name the files where the machine that pushed keeps them.
    assert "DETACH_REPAIR_NEEDED" in {w["code"] for w in last["warnings"]}
    assert not any(str(content_root(pid)) in path for path in _locations(world))
    assert _apply(world)["action"] == "repair"
    assert all(Path(path).is_file() for path in _locations(world))
    assert all(str(content_root(pid)) in path for path in _locations(world))

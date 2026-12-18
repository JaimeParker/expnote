"""`expnote export landmarks`: the one-way Markdown export of a project's landmarks.

Two worlds: the invented mini vault of the Phase 1 tests (a legacy,
vault-mounted project with two linked workspaces and a methodology store) and
a zero-vault SQLite-managed project. All text is placeholder content.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import unquote

import pytest
from minivault import write
from readkit import run
from test_managed_sqlite_carrier import PID, PNG
from test_managed_sqlite_carrier import world as managed_world  # noqa: F401
from test_xsearch_brief_read_links import AGENT, workspace_sql
from test_xsearch_brief_read_links import world as vault_world  # noqa: F401

from expnote.research import methodology_store as ms
from expnote.research.annotation_store import (
    TWO_STORE_MARKER,
    AnnotationStore,
    store_path,
)
from expnote.research.methodology_export import render_methodology
from expnote.research.writeback import project_state_dir
from expnote.workspace import config_home, data_home, default_workspace_dir

STAMP = "2026-03-04T05:06:07Z"
LOCAL = re.compile(r"localhost|127\.0\.0\.1", re.I)
LINK = re.compile(r"(?<!\\)\]\(([^)\s]+)\)")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != ".export.lock"
    }


def export(dest, *args, project="mockid", apply=True, stamp=STAMP):
    extra = ["--apply"] if apply else []
    return run(
        "export", "landmarks", "--dest", dest, "--project", project,
        "--exported-at", stamp, *args, *extra,
    )  # fmt: skip


def rels(body) -> dict[str, str]:
    return {f["rel"]: f["action"] for f in body["data"]["files"]}


def audit(project="mockid"):
    path = project_state_dir(project) / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def landmarks_audit(project="mockid"):
    return [
        r["payload"]
        for r in audit(project)
        if r["payload"].get("command") == "export.landmarks"
    ]


def pins(project="mockid"):
    with AnnotationStore.open_for_preview(project) as store:
        raw = store.meta_get("landmark_pins")
    return json.loads(raw) if raw else None


@pytest.fixture
def lw(vault_world):  # noqa: F811
    """The Phase 1 vault plus a draft plan, an Analysis note, a Runs DOC with a
    figure, a pending Ruling, and local URLs in the texts."""
    world = vault_world
    proj = world.proj
    write(proj / "plans/PLAN-900C--draft.md", "---\ntype: plan\nid: PLAN-900C\n"
          "status: draft\n---\n# Draft plan\n")  # fmt: skip
    write(
        proj / "analysis/Analysis Guide.md",
        "---\ntype: research-analysis\n---\n# Analysis Guide\n\n"
        "See [[PLAN-900A--demo|the plan]], [[RES-PLAN-900A#Part|the result]] and "
        "[[nothing-here]].\n\nFigure ![[demo_plot.png]] and `[[code-link]]`.\n\n"
        "Local http://localhost:8765/#/p/mockid/plan/PLAN-900A and "
        "[a route](http://127.0.0.1:8765/api/x) and [a web page](https://example.org/p).\n"
        "```\nhttp://localhost:1/kept-in-code-is-scrubbed\n```\n",
    )
    state = default_workspace_dir("w1")
    (state / "doc-assets/doc00001").mkdir(parents=True)
    (state / "doc-assets/doc00001/chart.png").write_bytes(PNG)
    workspace_sql(
        "w1",
        (
            "UPDATE docs SET body = ? WHERE id = 'doc00001'",
            (
                "# Analysis\n\nPlateau analysis of [[abcd1234]] and [[PLAN-900A]].\n\n"
                "![chart](chart.png)\n\n![[chart.png]]\n",
            ),
        ),
    )
    with AnnotationStore.open("mockid") as store:
        ms.propose_ruling(
            store, set_key="constraints", title="Only proposed",
            body="Never approved constraint text.", proposed_in="toy", by=AGENT,
        )  # fmt: skip
        ms.new_decision(
            store, title="Second open", question="Which unsettled choice?",
            options=[("a", "One"), ("b", "Two")], by=AGENT,
        )  # fmt: skip
    return world


def dest_of(world, name="Landmarks"):
    return world.root / name


# ---- 1. default scope -----------------------------------------------------------


def test_default_scope_and_settled_methodology(lw):
    dest = dest_of(lw)
    preview = export(dest, apply=False)
    assert preview["_exit"] == 4 and preview["data"]["dryRun"] is True
    assert not dest.exists()
    assert {a for a in rels(preview).values()} == {"create"}
    assert preview["data"]["confirmCommand"].endswith("--apply")

    body = export(dest)
    assert body["_exit"] == 0, body
    files = tree(dest)
    assert set(files) == {
        "INDEX.md",
        "Plans/PLAN-900A.md",
        "Results/RES-PLAN-900A.md",
        "Methodology/METHODOLOGY.md",
        ".expnote-export/MANIFEST.json",
    }
    method = files["Methodology/METHODOLOGY.md"].decode()
    assert "Dense reward shaping stays off." in method  # the in-force Ruling
    assert "Warmup lifted the plateau." in method  # a recorded Finding
    assert "Reward" in method and "scalar signal" in method  # an agreed term
    for unsettled in (
        "Never approved constraint text.",  # a proposed Ruling
        "Pick optimiser",
        "Which unsettled choice?",  # open Decisions
        "Does the bonus signal matter?",  # an open Question
        "Agents log every run.",  # a proposed working agreement
        "scale may drift",  # a Risk
    ):
        assert unsettled not in method
    index = files["INDEX.md"].decode()
    for link in ("Plans/PLAN-900A.md", "Results/RES-PLAN-900A.md",
                 "Methodology/METHODOLOGY.md"):  # fmt: skip
        assert f"]({link})" in index
    assert "PLAN-900C" not in index and "PLAN-900B" not in index
    # The full rendering is unchanged by the filter.
    with AnnotationStore.open_for_preview("mockid") as store:
        full = render_methodology(store)
        settled = render_methodology(store, only_settled=True)
    assert "Pick optimiser" in full and "scale may drift" in full
    assert "Never approved constraint text." in full
    assert "Pick optimiser" not in settled and "## Risks" not in settled
    assert "## Plans" not in settled

    again = export(dest)
    assert set(rels(again).values()) == {"unchanged"}


def test_include_evidence_and_superseded(lw):
    dest = dest_of(lw)
    body = export(dest, "--include-evidence", "--include-superseded")
    assert body["_exit"] == 0, body
    files = tree(dest)
    plans = {r for r in files if r.startswith("Plans/")}
    assert plans == {
        "Plans/PLAN-900A.md", "Plans/PLAN-900B.md", "Plans/PLAN-900C.md",
    }  # fmt: skip
    assert any(r.startswith("Evidence/") for r in files)
    assert any(r.startswith("_assets/") for r in files)
    assert body["data"]["counts"]["create"] == len(files) - 1  # the manifest


# ---- 2. pins --------------------------------------------------------------------


def test_pin_and_unpin_analysis_and_runs_doc(lw):
    dest = dest_of(lw)
    before = export(dest, "--pin", "Analysis Guide", "--pin", "doc00001", apply=False)
    assert before["_exit"] == 4
    assert before["data"]["pins"] == ["Analysis Guide", "w1:doc00001"]
    assert pins() is None  # a preview never stores a pin

    body = export(dest, "--pin", "Analysis Guide", "--pin", "doc00001")
    assert body["_exit"] == 0, body
    assert pins() == ["Analysis Guide", "w1:doc00001"]
    files = tree(dest)
    assert {r for r in files if r.startswith("Analysis/")} == {
        "Analysis/Analysis-Guide.md",
        "Analysis/doc00001.md",
    }
    guide = files["Analysis/Analysis-Guide.md"].decode()
    assert "(../Plans/PLAN-900A.md)" in guide  # a link to an exported note
    assert "[the result](../Results/RES-PLAN-900A.md#Part)" in guide
    assert "nothing-here" in guide and "](nothing-here" not in guide
    assert "`[[code-link]]`" in guide  # inline code stays as written
    # a later export keeps the stored pins, an unpin removes one
    keep = export(dest)
    assert keep["data"]["pins"] == ["Analysis Guide", "w1:doc00001"]
    gone = export(dest, "--unpin", "w1:doc00001")
    assert gone["data"]["pins"] == ["Analysis Guide"]
    assert pins() == ["Analysis Guide"]
    assert (dest / "Analysis/doc00001.md").is_file()  # an export never deletes
    assert export(dest, "--unpin", "Analysis Guide")["data"]["pins"] == []
    assert pins() == []

    # only an Analysis document or a Runs DOC can be pinned
    wrong = export(dest, "--pin", "PLAN-900A", apply=False)
    assert wrong["_exit"] == 2 and wrong["error"]["code"] == "LANDMARK_PIN_NOT_PINNABLE"
    missing = export(dest, "--pin", "no-such-thing", apply=False)
    assert missing["_exit"] == 3 and missing["error"]["code"] == "ADDRESS_NOT_FOUND"
    both = export(dest, "--pin", "w1:doc00001", "--unpin", "w1:doc00001", apply=False)
    assert both["_exit"] == 2
    alias_both = export(
        dest, "--pin", "doc00001", "--unpin", "w1:doc00001", apply=False
    )
    assert alias_both["_exit"] == 2


# ---- 3. deterministic bytes, frontmatter, links, assets -------------------------


def test_deterministic_relative_links_assets_and_no_local_urls(lw, tmp_path):
    args = (
        "--pin", "Analysis Guide", "--pin", "w1:doc00001",
        "--include-evidence", "--include-superseded",
    )  # fmt: skip
    first, second = dest_of(lw, "A"), dest_of(lw, "B")
    one = export(first, *args)
    two = export(second, *args)
    assert one["_exit"] == two["_exit"] == 0, (one, two)
    assert tree(first) == tree(second)  # byte for byte
    files = tree(first)
    manifest = json.loads(files[".expnote-export/MANIFEST.json"])
    assert manifest["projectId"] == "mockid" and manifest["exportedAt"] == STAMP
    assert one["data"]["manifest"] == manifest
    names = [f["rel"] for f in manifest["files"]]
    assert names == sorted(names)
    assert set(names) == set(files) - {".expnote-export/MANIFEST.json"}
    for entry in manifest["files"]:
        assert entry["sha256"] == sha(files[entry["rel"]])
        assert set(entry) == {"rel", "sha256", "sourceNs", "sourceRef", "title"}
    by_rel = {f["rel"]: f for f in manifest["files"]}
    assert by_rel["Plans/PLAN-900A.md"]["sourceNs"] == "plan"
    assert by_rel["Plans/PLAN-900A.md"]["sourceRef"] == "PLAN-900A"
    assert by_rel["Analysis/doc00001.md"]["sourceNs"] == "wsdoc"
    assert by_rel["Analysis/doc00001.md"]["sourceRef"] == "w1:doc00001"

    texts = {r: b.decode() for r, b in files.items() if r.endswith((".md", ".json"))}
    for rel, text in texts.items():
        assert not LOCAL.search(text), rel
    plan = texts["Plans/PLAN-900A.md"]
    assert plan.startswith("---\naliases: [")
    assert f'exported_at: "{STAMP}"' in plan
    assert 'expnote_ns: "plan"' in plan and 'expnote_ref: "PLAN-900A"' in plan
    assert "PLAN-900A：演示" in plan.split("---")[1]  # the title is the alias

    # every relative link and embed names a file of the export
    for rel, text in texts.items():
        if not rel.endswith(".md"):
            continue
        for target in LINK.findall(text):
            if target.startswith(("http://", "https://")):
                continue
            path = (Path(rel).parent / unquote(target.split("#")[0])).as_posix()
            assert os.path.normpath(path) in files, (rel, target)
    # figures are copied once, content addressed, whoever embeds them
    assets = {r for r in files if r.startswith("_assets/")}
    plot = [r for r in assets if r.endswith("-demo_plot.png")]
    chart = [r for r in assets if r.endswith("-chart.png")]
    assert len(plot) == 1 and len(chart) == 1 and len(assets) == 2
    assert re.fullmatch(r"_assets/[0-9a-f]{12}-demo_plot\.png", plot[0])
    assert files[chart[0]] == PNG
    assert f"![chart](../{chart[0]})" in texts["Analysis/doc00001.md"]
    assert f"![](../{chart[0]})" in texts["Analysis/doc00001.md"]
    assert f"![](../{plot[0]})" in texts["Analysis/Analysis-Guide.md"]
    assert any(f"(../{plot[0]})" in t for t in texts.values())
    assert "http://localhost" not in texts["Analysis/Analysis-Guide.md"]
    assert "(local URL omitted)" in texts["Analysis/Analysis-Guide.md"]
    assert "https://example.org/p" in texts["Analysis/Analysis-Guide.md"]

    # a different timestamp is a different export, a repeat is not
    later = export(first, *args, stamp="2026-03-05T00:00:00Z")
    assert later["data"]["counts"]["diverged"] == 0
    assert later["data"]["counts"]["update"] >= 1


# ---- 4. divergence ----------------------------------------------------------------


def test_diverged_file_is_skipped_until_forced(lw):
    dest = dest_of(lw)
    assert export(dest)["_exit"] == 0
    mine = dest / "Plans/PLAN-900A.md"
    edited = mine.read_text() + "\nMy own note.\n"
    mine.write_text(edited)
    stray = dest / "my-notes.md"
    stray.write_text("keep me\n")
    other = dest / "Plans/Mine.md"
    other.write_text("also mine\n")

    skipped = export(dest)
    assert skipped["_exit"] == 0, skipped
    warning = [w for w in skipped["warnings"] if w["code"] == "EXPORT_DIVERGED"]
    assert [w["path"] for w in warning] == ["Plans/PLAN-900A.md"]
    assert rels(skipped)["Plans/PLAN-900A.md"] == "diverged"
    assert mine.read_text() == edited
    assert stray.read_text() == "keep me\n" and other.read_text() == "also mine\n"
    # still diverged (and still untouched) on the next export, with the
    # previous record kept so the file is not mistaken for new
    again = export(dest)
    assert rels(again)["Plans/PLAN-900A.md"] == "diverged"
    manifest = json.loads((dest / ".expnote-export/MANIFEST.json").read_text())
    assert "Plans/PLAN-900A.md" in {f["rel"] for f in manifest["files"]}

    # other files still follow a changed export
    moved = export(dest, stamp="2026-04-01T00:00:00Z")
    actions = rels(moved)
    assert actions["Plans/PLAN-900A.md"] == "diverged"
    assert actions["Results/RES-PLAN-900A.md"] == "update"
    assert mine.read_text() == edited

    forced = export(dest, "--force", stamp="2026-04-01T00:00:00Z")
    assert forced["_exit"] == 0 and not forced["warnings"]
    assert rels(forced)["Plans/PLAN-900A.md"] == "update"
    assert "My own note." not in mine.read_text()
    assert stray.read_text() == "keep me\n" and other.read_text() == "also mine\n"
    assert set(rels(export(dest, stamp="2026-04-01T00:00:00Z")).values()) == {
        "unchanged"
    }

    # a file expnote never wrote, at a path it wants, is the user's too
    (dest / "Results/RES-PLAN-900A.md").unlink()
    (dest / "Results/RES-PLAN-900A.md").write_text("user text\n")
    (dest / ".expnote-export/MANIFEST.json").unlink()
    lost = export(dest, stamp="2026-04-01T00:00:00Z")
    assert rels(lost)["Results/RES-PLAN-900A.md"] == "diverged"
    assert (dest / "Results/RES-PLAN-900A.md").read_text() == "user text\n"
    # a preview shows it without writing
    preview = export(dest, "--force", apply=False, stamp="2026-04-01T00:00:00Z")
    assert preview["_exit"] == 4
    assert [
        f["forced"] for f in preview["data"]["files"]
        if f["rel"] == "Results/RES-PLAN-900A.md"
    ] == [True]  # fmt: skip
    assert (dest / "Results/RES-PLAN-900A.md").read_text() == "user text\n"


# ---- 5. where it may write ------------------------------------------------------


def refused(world, dest, code="EXPORT_DEST_REFUSED"):
    before = tree(world.root)
    body = export(dest, apply=True)
    assert body["_exit"] == 2, body
    assert body["error"]["code"] == code, body
    assert tree(world.root) == before
    return body


def test_destination_boundaries(lw, tmp_path):
    proj = lw.proj
    images = lw.root / "40 Resources/42 Assets/Images/New Toy RL"
    # a dedicated subfolder of the vault is the use case
    assert export(lw.root / "Landmarks", apply=False)["_exit"] == 4
    assert export(lw.root / "Some Folder" / "Landmarks")["_exit"] == 0
    for forbidden in (
        proj,
        proj / "Exports",
        images,
        images / "out",
        lw.root,  # holds the project folder
        lw.root / "10 Projects",
        data_home(),
        data_home() / "projects" / "x",
        config_home(),
        Path.home(),
        Path.home().parent,
        Path("/"),
    ):
        refused(lw, forbidden)
    assert not (proj / "Exports").exists() and not (proj / ".expnote-export").exists()

    file = tmp_path / "a-file"
    file.write_text("x")
    refused(lw, file)
    missing = run("export", "landmarks", "--project", "mockid", "--apply")
    assert missing["_exit"] == 2 and missing["error"]["code"] == "USAGE_MISSING_OPTION"


def test_symlinks_are_refused(lw, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    refused(lw, link)
    refused(lw, link / "Landmarks")
    assert list(real.iterdir()) == []

    dest = dest_of(lw)
    assert export(dest)["_exit"] == 0
    outside = tmp_path / "outside"
    outside.mkdir()
    # a managed folder replaced by a link
    (dest / "Results").rename(tmp_path / "moved-results")
    (dest / "Results").symlink_to(outside, target_is_directory=True)
    body = export(dest, stamp="2026-05-01T00:00:00Z")
    assert body["_exit"] == 5 and body["error"]["code"] == "EXPORT_PATH_UNSAFE"
    assert list(outside.iterdir()) == []
    (dest / "Results").unlink()
    (tmp_path / "moved-results").rename(dest / "Results")
    # a managed file replaced by a link
    target = tmp_path / "target.md"
    target.write_text("untouched\n")
    (dest / "Plans/PLAN-900A.md").unlink()
    (dest / "Plans/PLAN-900A.md").symlink_to(target)
    before_pins = pins()
    body = export(dest, "--pin", "doc00001", stamp="2026-05-01T00:00:00Z")
    assert body["_exit"] == 5 and body["error"]["code"] == "EXPORT_PATH_UNSAFE"
    assert target.read_text() == "untouched\n"
    assert pins() == before_pins  # failed export must not mutate stored pins
    # the manifest and the lock are managed files too
    (dest / "Plans/PLAN-900A.md").unlink()
    (dest / "Plans/PLAN-900A.md").write_text("x")
    (dest / ".expnote-export/MANIFEST.json").unlink()
    (dest / ".expnote-export/MANIFEST.json").symlink_to(target)
    body = export(dest, "--force", stamp="2026-05-01T00:00:00Z")
    assert body["_exit"] == 5
    assert target.read_text() == "untouched\n"


# ---- 6. both project kinds, read-only sources, audit ----------------------------


def test_reads_never_recover_or_migrate_and_writes_an_audit_event(lw):
    state = project_state_dir("mockid")
    store_before = store_path("mockid").read_bytes()
    workspace = default_workspace_dir("w1") / "expnote.sqlite"
    workspace_before = workspace.read_bytes()
    dest = dest_of(lw)
    assert export(dest, "--pin", "doc00001", apply=False)["_exit"] == 4
    assert store_path("mockid").read_bytes() == store_before
    assert landmarks_audit() == []  # a preview records nothing

    body = export(dest)  # no pin changes: the store is not opened for a write
    assert body["_exit"] == 0
    assert store_path("mockid").read_bytes() == store_before
    assert workspace.read_bytes() == workspace_before
    (event,) = landmarks_audit()
    assert event["op"] == "export-landmarks" and event["dest"] == str(dest)
    assert "Plans/PLAN-900A.md" in event["created"] and event["diverged"] == []
    assert event["pins"] == []
    # a repeat with a new pin records the run again
    export(dest, "--pin", "doc00001")
    assert landmarks_audit()[1]["pins"] == ["w1:doc00001"]
    assert workspace.read_bytes() == workspace_before

    marker = state / TWO_STORE_MARKER
    marker.write_text("{}")
    other = dest_of(lw, "Other")
    for apply in (False, True):
        blocked = export(other, apply=apply)
        assert blocked["_exit"] == 5
        assert blocked["error"]["code"] == "STORE_RECOVERY_PENDING"
    assert marker.read_text() == "{}" and not other.exists()


def test_managed_zero_vault_project(managed_world, tmp_path):  # noqa: F811
    dest = tmp_path / "Obsidian" / "Landmarks"
    body = export(dest, project=PID)
    assert body["_exit"] == 0, body
    files = tree(dest)
    assert set(files) == {
        "INDEX.md", "Plans/PLAN-1.md", ".expnote-export/MANIFEST.json",
    }  # fmt: skip
    # a managed project's own folders are never a destination
    state = project_state_dir(PID)
    for forbidden in (state, state / "images", state / "exports"):
        refused_body = export(forbidden, project=PID)
        assert refused_body["_exit"] == 2, forbidden

    full = export(
        dest, "--include-evidence", "--include-superseded", "--pin", "Demo guide",
        project=PID,
    )  # fmt: skip
    assert full["_exit"] == 0, full
    files = tree(dest)
    assert "Results/RES-PLAN-1.md" in files or any(
        r.startswith("Results/") for r in files
    )
    assert "Analysis/Demo-guide.md" in files
    assert pins(PID) == ["Demo guide"]
    asset = [r for r in files if r.startswith("_assets/")]
    assert len(asset) == 1 and files[asset[0]] == PNG
    evidence = next(r for r in files if r.startswith("Evidence/"))
    assert f"(../{asset[0]})" in files[evidence].decode()
    assert not any(LOCAL.search(b.decode()) for r, b in files.items()
                   if r.endswith((".md", ".json")))  # fmt: skip
    assert landmarks_audit(PID)
    assert export(dest, "--include-evidence", "--include-superseded",
                  project=PID)["data"]["counts"]["diverged"] == 0  # fmt: skip

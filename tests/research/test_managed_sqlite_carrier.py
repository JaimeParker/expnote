"""A zero-vault project (`project init NAME`): every Overview document lives in
`annotations.sqlite`; no Markdown file exists except the profile note."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tomllib
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from readkit import data, invoke, run

from expnote.research.annotation_store import AnnotationStore, store_path
from expnote.research.carriers import SqliteCarrier
from expnote.research.document_model import AnalysisDoc, load_document
from expnote.research.errors import ResearchError
from expnote.research.registry import load_registry, registry_path
from expnote.research.view import open_view
from expnote.research.web_routes import create_research_app
from expnote.research.writeback import project_state_dir

PID = "demo-standalone"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
)
ANALYSIS = (
    "---\ntype: research-guide\ntitle: Demo guide\n---\n# Demo guide\n\n"
    "Guide paragraph about the standalone project.\n"
)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _cmd(*args):
    return run(*args, "--project", PID)


def _ok(*args):
    return data(*args, "--project", PID)


def _fails(body=None):
    body = body or _cmd("check")
    return [f for f in body["data"]["findings"] if f["level"] == "FAIL"]


def _audit():
    path = project_state_dir(PID) / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def _md_files():
    return sorted(
        p
        for p in project_state_dir(PID).rglob("*.md")
        # backups, workflow revision snapshots and publication proposals are state
        if not {"backups", "revisions", "proposals"} & set(p.parts)
    )


WORKFLOW = (
    '{"deliverables":[{"id":"demo","question":"Does it hold?",'
    '"criteria":"Apply the PLAN criterion","review":"agent","files":["output"]}]}'
)


def approve_plan(tmp_path, plan="PLAN-1"):
    """Submit and approve a plan the way a user does: plan request, a confirmed
    decision, `plan submit`. Workflow state lives in decisions.sqlite."""
    steps = (
        ("methodology", "plan", "request", plan, "--quote", "Please run this plan.",
         "--agent", "test-model"),
    )  # fmt: skip
    for step in steps:
        assert _cmd(*step, "--apply")["_exit"] == 0
    made = _cmd(
        "decision", "new", "--title", f"{plan} approval", "--layer", "research",
        "--decided", "Do A.", "--reason", "Because B.", "--plans", plan, "--apply",
    )  # fmt: skip
    assert made["_exit"] == 0, made
    ident = made["data"]["id"]
    flow = tmp_path / "workflow.json"
    flow.write_text(WORKFLOW)
    submitted = _cmd("plan", "submit", plan, "--decision", ident, "--workflow", flow,
                     "--apply")  # fmt: skip
    assert submitted["_exit"] == 0, submitted
    confirmed = _cmd("decision", "set", ident, "--status", "confirmed",
                     "--authorization", "User said: go ahead", "--apply")  # fmt: skip
    assert confirmed["_exit"] == 0, confirmed
    return ident


@pytest.fixture
def world(tmp_path):
    result = invoke("project", "init", PID, "--apply", "--json")
    assert result.exit_code == 0, result.output
    assert invoke("new", "plan", "--id", "PLAN-1", "--title", "Demo plan", "--apply",
                  "--json", "--project", PID).exit_code == 0  # fmt: skip
    approve_plan(tmp_path)
    for args in (
        ("new", "exec", "--plan", "PLAN-1", "--stage", "s1", "--title", "Demo exec"),
        ("new", "ev", "--plan", "PLAN-1", "--exec", "PLAN-1-s1", "--title", "Demo ev"),
        ("new", "res", "--plan", "PLAN-1", "--title", "Demo res"),
    ):
        assert invoke(*args, "--apply", "--json", "--project", PID).exit_code == 0
    images = project_state_dir(PID) / "images"
    (images / "demo.png").write_bytes(PNG)
    # A new EV/RES still has empty required fields (also in a vault project):
    # fill them through the carrier the way a user edit would.
    with open_view(PID) as view:
        ev = load_document(view, "evidence", "EV--PLAN-1 Demo ev")
        res = load_document(view, "result", "RES--PLAN-1 Demo res")
        with AnnotationStore.open(PID) as store, store.transaction():
            text = ev.note.text.replace("figures: []", 'figures: ["demo.png"]')
            text = text.replace("## Figures\n", "## Figures\n\n![[demo.png]]\n")
            ev.write_body(
                store, text, expected_sha256=ev.body_sha256(), actor="cli",
                source="publish",
            )  # fmt: skip
            text = res.note.text.replace(
                "evidence: []", 'evidence: ["[[EV--PLAN-1 Demo ev]]"]'
            )
            res.write_body(
                store, text, expected_sha256=res.body_sha256(), actor="cli",
                source="publish",
            )  # fmt: skip
            SqliteCarrier(store, actor="cli").create(
                kind="analysis",
                slug="Demo guide",
                title="Demo guide",
                data=ANALYSIS.encode(),
            )
    return tmp_path


def test_project_init_dry_run_then_apply(tmp_path):
    dry = invoke("project", "init", PID, "--json")
    assert dry.exit_code == 4
    body = json.loads(dry.stdout)["data"]
    assert body["layout"] == "managed" and body["carrier"] == "sqlite"
    assert not project_state_dir(PID).exists()
    assert not registry_path().exists()

    applied = invoke("project", "init", PID, "--apply", "--json")
    assert applied.exit_code == 0, applied.output
    state = project_state_dir(PID)
    assert (state / "profile.md").is_file() and (state / "images").is_dir()
    assert store_path(PID).is_file()
    entry = load_registry().projects[PID]
    assert (entry.layout, entry.carrier) == ("managed", "sqlite")
    assert Path(entry.vault_root) == Path(entry.project_dir) == state
    assert Path(entry.images_dir) == state / "images"
    assert Path(entry.profile_note) == state / "profile.md"
    assert entry.evidence_in_vault is False and entry.results_in_vault is False
    raw = tomllib.loads(registry_path().read_text())["projects"][PID]
    assert raw["carrier"] == "sqlite" and raw["layout"] == "managed"
    assert [p.name for p in _md_files()] == ["profile.md"]
    assert any(r["payload"].get("command") == "project init" for r in _audit())
    # The stored vault needs no .obsidian probe, and a repeat is a no-op bind.
    assert not (state / ".obsidian").exists()
    again = invoke("project", "init", PID, "--apply", "--json")
    assert again.exit_code == 0, again.output
    # The old flags stay a different flow; mixing them is refused.
    mixed = invoke("project", "init", PID, "--project-dir", tmp_path / "x", "--json")
    assert mixed.exit_code == 2
    invalid = invoke("project", "init", "Bad Id!", "--apply", "--json")
    assert invalid.exit_code != 0


def test_documents_exist_only_in_sqlite(world):
    assert [p.name for p in _md_files()] == ["profile.md"]
    with closing(sqlite3.connect(store_path(PID))) as conn:
        rows = conn.execute(
            "SELECT doc_kind, slug, carrier, file_key FROM discussion_docs "
            "WHERE topic_id IS NULL ORDER BY doc_id"
        ).fetchall()
    assert {r[2] for r in rows} == {"sqlite"}
    assert {r[0] for r in rows} == {"plan", "evidence", "result", "analysis"}
    assert not [r[3] for r in rows if r[3].startswith("@docs/DOC-")]
    assert not _fails()
    assert _cmd("doctor")["_exit"] == 0

    plans = _ok("plan", "list")
    assert [p["id"] for p in plans["plans"]] == ["PLAN-1"]
    assert [e["stem"] for e in _ok("ev", "list")["ev"]] == ["EV--PLAN-1 Demo ev"]
    assert _ok("read", "PLAN-1")
    assert _cmd("read", "PLAN-1")["_exit"] == 0
    hits = _ok("search", "Guide paragraph")
    assert json.dumps(hits).count("Demo guide") >= 1
    assert _ok("links", "PLAN-1") is not None
    assert _ok("backlinks", "PLAN-1") is not None
    brief = _cmd("project", "brief")
    assert brief["_exit"] == 0


def test_write_goes_through_the_carrier(world):
    with open_view(PID) as view:
        analysis = load_document(view, "analysis", "Demo guide")
        assert isinstance(analysis, AnalysisDoc)
        assert analysis.body_sha256() == _sha(ANALYSIS.encode())
        first = ANALYSIS + "\nSecond paragraph.\n"
        with AnnotationStore.open(PID) as store, store.transaction():
            done = analysis.write_body(
                store, first, expected_sha256=analysis.body_sha256(),
                actor="cli", source="publish", change_note="edit",
            )  # fmt: skip
        assert set(done) == {"docId", "versionSeq", "sha256", "amendRev", "amended"}
        assert (done["amendRev"], done["amended"]) == (0, False)
        assert done["versionSeq"] == 2 and done["sha256"] == _sha(first.encode())
        # A stale hash is refused and nothing is written.
        with AnnotationStore.open(PID) as store, store.transaction():
            with pytest.raises(ResearchError) as refused:
                analysis.write_body(
                    store, ANALYSIS + "x", expected_sha256=_sha(b"stale"),
                    actor="cli", source="publish",
                )  # fmt: skip
        assert refused.value.code == "CONFLICT" and refused.value.exit_code == 5
    with AnnotationStore.open(PID) as store:
        row = store.get("discussion_docs", done["docId"])
        assert row["current_version_seq"] == 2 and row["version"] >= 2
        versions = store.conn.execute(
            "SELECT version_seq, sha256, source FROM doc_versions WHERE doc_id=? "
            "ORDER BY version_seq",
            (done["docId"],),
        ).fetchall()
        assert [v[0] for v in versions] == [1, 2]
        # The pre-image is still stored, byte for byte.
        carrier = SqliteCarrier(store)
        assert carrier.text_by_sha(versions[0][1]) == ANALYSIS.encode()
        assert carrier.read(done["docId"]) == first.encode()
    assert [p.name for p in _md_files()] == ["profile.md"]
    assert not _fails()


def _candidate(tmp_path, text: bytes, name="generated.md"):
    path = tmp_path / name
    path.write_bytes(text)
    return str(path)


def test_write_commands_use_the_carrier_with_cas_audit_and_reindex(world):
    stem = "EV--PLAN-1 Demo ev"
    with AnnotationStore.open(PID) as store:
        before = store.get("discussion_docs", "EV-PLAN-1-1")
        old_text = SqliteCarrier(store).read("EV-PLAN-1-1")
    audits = len(_audit())
    candidate = _candidate(world, old_text + b"\nGenerated from saved runs.\n")
    cmd = ("ev", "publish", "--new-version",
    stem, "--from-file", candidate, "--apply", "--no-quiet")
    # `ev publish` first stages the candidate, then registers it against the head.
    staged = _cmd(*cmd)
    assert staged["_exit"] == 0 and staged["data"]["pending"], staged
    assert staged["data"]["currentSha256"] == before["current_sha256"]
    done = _cmd(*cmd, "--expected-sha256", before["current_sha256"])
    assert done["_exit"] == 0 and not done["data"]["pending"], done
    with AnnotationStore.open(PID) as store:
        after = store.get("discussion_docs", "EV-PLAN-1-1")
        assert after["current_version_seq"] == before["current_version_seq"] + 1
        assert after["current_sha256"] != before["current_sha256"]
        assert SqliteCarrier(store).text_by_sha(before["current_sha256"]) == old_text
        source = store.conn.execute(
            "SELECT source FROM doc_versions WHERE doc_id='EV-PLAN-1-1' "
            "ORDER BY version_seq DESC LIMIT 1"
        ).fetchone()[0]
        assert source == "publish"
    records = _audit()[audits:]
    assert any(
        r["payload"].get("carrier") == "sqlite"
        and r["payload"].get("docId") == "EV-PLAN-1-1"
        for r in records
    ), records
    # The index follows the write: the next read sees the new text.
    assert "Generated from saved runs." in json.dumps(_ok("read", "EV-PLAN-1-1"))
    # A stale hash is refused (CAS_MISMATCH, exit 5) and nothing changes.
    again = _candidate(world, old_text + b"\nAnother output.\n", "again.md")
    stale = _cmd(
        "ev", "publish", "--new-version",
        stem, "--from-file", again, "--apply", "--no-quiet",
        "--expected-sha256", before["current_sha256"],
    )  # fmt: skip
    assert stale["_exit"] == 5, stale
    with AnnotationStore.open(PID) as store:
        assert (
            store.get("discussion_docs", "EV-PLAN-1-1")["current_sha256"]
            == (after["current_sha256"])
        )
    assert [p.name for p in _md_files()] == ["profile.md"]


def test_publishing_a_new_document_reports_its_canonical_carried_path(world):
    """A newly published SQLite-carried EV is named by the doc id it was assigned,
    not by the provisional `@docs/<slug>.md` the command planned."""
    import re

    with AnnotationStore.open(PID) as store:
        text = SqliteCarrier(store).read("EV-PLAN-1-1").decode()
    text = re.sub(r"^(record_id|aliases):.*\n", "", text, flags=re.M)
    candidate = _candidate(world, text.encode(), "fresh.md")
    stem = "EV--PLAN-1 Fresh"
    cmd = ("ev", "publish", "--new-version",
    stem, "--from-file", candidate, "--apply", "--no-quiet")
    made = _cmd(*cmd)
    assert made["_exit"] == 0, made
    with AnnotationStore.open(PID) as store:
        (row,) = [
            r
            for r in store.rows("discussion_docs")
            if r["topic_id"] is None and r["slug"] == stem
        ]
    assert row["doc_id"] == "EV-PLAN-1-2"
    canonical = f"@docs/{row['doc_id']}.md"
    assert made["data"]["path"].endswith(canonical), made["data"]["path"]
    assert made["data"]["docId"] == row["doc_id"]
    change = next(c for c in made["data"]["changes"] if c["path"].startswith("@docs/"))
    assert change["path"] == canonical and change["requestedPath"] != canonical
    assert [p.name for p in _md_files()] == ["profile.md"]


def test_revision_reads_both_carriers(world):
    with AnnotationStore.open(PID) as store:
        row = store.get("discussion_docs", "PLAN-1")
        sha = row["current_sha256"]
        text = SqliteCarrier(store).text_by_sha(sha)
    # `expnote revision <sha>` reads the stored text.
    shown = invoke("revision", sha, "--project", PID, "--json")
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.stdout)["data"]["text"] == text.decode()
    missing = invoke("revision", "0" * 64, "--project", PID, "--json")
    assert missing.exit_code != 0
    # A revision file on disk is read too, and a file whose name lies is not.
    revisions = project_state_dir(PID) / "revisions"
    revisions.mkdir(exist_ok=True)
    legacy = b"---\ntype: plan\nid: PLAN-OLD\n---\n# Old\n"
    (revisions / f"{_sha(legacy)}.md").write_bytes(legacy)
    (revisions / f"{'a' * 64}.md").write_bytes(b"not what the name says")
    assert invoke("revision", _sha(legacy), "--project", PID, "--json").exit_code == 0
    assert invoke("revision", "a" * 64, "--project", PID, "--json").exit_code != 0
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    base = f"/api/research/projects/{PID}"
    ok = client.get(f"{base}/revision/{sha}")
    assert ok.status_code == 200
    page = ok.json()["data"]
    assert page["revision"] == sha and page["title"] == "Demo plan"
    assert "What to test" in page["html"]
    # The page lists only revisions the project knows; a stray file is not one.
    assert client.get(f"{base}/revision/{_sha(legacy)}").status_code == 404
    assert client.get(f"{base}/revision/{'0' * 64}").status_code == 404
    # Reading never wrote anything into the store.
    with closing(sqlite3.connect(store_path(PID))) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM doc_texts WHERE sha256 IN (?,?)",
            (_sha(legacy), "a" * 64),
        ).fetchone() == (0,)


def test_web_pages_for_virtual_notes(world):
    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    base = f"/api/research/projects/{PID}"
    for route in (
        "/plans/PLAN-1",
        "/ev/EV--PLAN-1 Demo ev",
        "/note/Demo guide",
        "/plans",
        "/check",
        "/doctor",
    ):
        response = client.get(base + route)
        assert response.status_code == 200, (route, response.text[:300])
    annotated = client.get(f"{base}/plans/PLAN-1?annotations=1")
    assert annotated.status_code == 200
    assert [p.name for p in _md_files()] == ["profile.md"]


def test_only_the_state_directory_changes(world):
    # Nothing else was created beside the state directory: no vault folder.
    home = Path(project_state_dir(PID)).parent.parent.parent
    assert home.name == "expnote"
    assert not [
        p for p in home.rglob("*.md") if "projects" not in p.relative_to(home).parts
    ]


def test_a_failure_between_the_document_write_and_the_decision_commit_changes_neither(
    world, monkeypatch
):
    """`ev publish` writes the carried document (annotations.sqlite) and the
    workflow state (decisions.sqlite) in one two-store commit. Failing right
    before the commit leaves both stores, and the state directory, as they were."""
    from expnote.research import annotation_store as annotations

    stem = "EV--PLAN-1 Demo ev"
    with AnnotationStore.open(PID) as store:
        before = dict(store.get("discussion_docs", "EV-PLAN-1-1"))
        old_text = SqliteCarrier(store).read("EV-PLAN-1-1")
    decisions_path = project_state_dir(PID) / "decisions.sqlite"
    candidate = _candidate(world, old_text + b"\nGenerated.\n")
    cmd = ("ev", "publish", "--new-version",
    stem, "--from-file", candidate, "--apply", "--no-quiet")
    staged = _cmd(*cmd)
    assert staged["_exit"] == 0 and staged["data"]["pending"]
    with closing(sqlite3.connect(decisions_path)) as conn:
        state_staged = conn.execute("SELECT * FROM workflow ORDER BY 1").fetchall()
    audits = len(_audit())

    def boom(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(annotations, "_write_marker", boom)
        failed = invoke(
            *cmd, "--expected-sha256", before["current_sha256"], "--json",
            "--project", PID,
        )  # fmt: skip
    assert failed.exit_code != 0

    state_dir = project_state_dir(PID)
    assert not (state_dir / annotations.TWO_STORE_MARKER).exists()
    assert not (state_dir / annotations.TWO_STORE_BACKUP).exists()
    with AnnotationStore.open(PID) as store:
        row = store.get("discussion_docs", "EV-PLAN-1-1")
        assert row["current_sha256"] == before["current_sha256"]
        assert row["current_version_seq"] == before["current_version_seq"]
        assert SqliteCarrier(store).read("EV-PLAN-1-1") == old_text
    with closing(sqlite3.connect(decisions_path)) as conn:
        assert conn.execute("SELECT * FROM workflow ORDER BY 1").fetchall() == (
            state_staged
        )
    assert len(_audit()) == audits  # no audit line for a write that did not happen
    # Nothing is stuck: the same command now goes through.
    done = _cmd(*cmd, "--expected-sha256", before["current_sha256"])
    assert done["_exit"] == 0 and not done["data"]["pending"], done


def test_document_refs_open_the_page_of_the_note_they_are(world):
    """DOC-n of a carried document links to the page of its note type: an
    exec-plan or an appendix has no plan/ev page of its own, so it opens as a
    note; an Overview annotation opens on that page, not a methodology doc."""
    from expnote.research import refs

    with open_view(PID) as view, AnnotationStore.open_for_preview(PID) as store:
        rows = {
            r["slug"]: r
            for r in store.rows("discussion_docs")
            if r["topic_id"] is None and r["carrier"] == "sqlite"
        }
        by_type = {}
        for note in view.snapshot.notes:
            if note.carrier == "sqlite":
                by_type[note.type] = refs.resolve_ref(view, note.doc_id).href
        assert rows
    pid = PID
    assert by_type["plan"] == f"#/p/{pid}/plan/PLAN-1"
    assert by_type["exec-plan"].startswith(f"#/p/{pid}/note/")
    assert by_type["evidence"].startswith(f"#/p/{pid}/ev/")
    assert by_type["evidence-appendix"].startswith(f"#/p/{pid}/note/")
    assert by_type["result"].startswith(f"#/p/{pid}/note/")
    assert "/methodology/doc/" not in "".join(by_type.values())


def test_page_targets_open_the_page_of_the_note_they_are(world):
    """The `pageTarget` of a stored exec-plan names its note page: the plan page
    has no such plan. A plan keeps its plan page."""
    from expnote.research.methodology_views import annotated_document

    client = TestClient(create_research_app(), base_url="http://127.0.0.1:8812")
    with open_view(PID) as view, AnnotationStore.open_for_preview(PID) as store:
        targets = {
            note.type: annotated_document(store, view.context, note.doc_id)[
                "pageTarget"
            ]
            for note in view.snapshot.notes
            if note.carrier == "sqlite" and note.type in ("plan", "exec-plan")
        }
    assert targets["plan"]["path"] == "plan/PLAN-1"
    assert targets["exec-plan"]["kind"] == "note"
    assert targets["exec-plan"]["href"].startswith(f"#/p/{PID}/note/")
    page = client.get(
        f"/api/research/projects/{PID}/{targets['exec-plan']['path']}",
        params={"annotations": "1"},
    )
    assert page.status_code == 200, page.text
    assert page.json()["data"]["annotation"]["docId"] == targets["exec-plan"]["docId"]


def test_an_overview_annotation_opens_on_the_page_of_its_carried_note(world):
    """A published annotation of a SQLite-carried Overview document resolves to
    the plan / evidence page of that note (with `?ann=`), never to the
    methodology document page a discussion topic has."""
    from expnote.research import refs
    from expnote.research.annotation_address import render_address

    with open_view(PID) as view:
        made = {}
        with AnnotationStore.open(PID) as store, store.transaction():
            for kind, ident, word in (
                ("plan", "PLAN-1", "Demo"),
                ("evidence", "EV--PLAN-1 Demo ev", "Demo"),
            ):
                doc = load_document(view, kind, ident, store=store)
                made[kind] = doc.create_annotation(
                    store,
                    body=f"check the {kind}",
                    anchor={"exact": word},
                    expected_sha256=doc.body_sha256(),
                )
        pages = {"plan": "plan/PLAN-1", "evidence": "ev/EV-PLAN-1-1"}
        for kind, page in pages.items():
            ann = made[kind]
            assert ann["topic_id"] is None and ann["doc_id"] == page.split("/")[1]
            address = render_address(
                ann["scope_kind"], ann["scope_id"], ann["local_no"]
            )
            found = refs.resolve_ref(view, address)
            assert found.resolution in ("ok", "alias"), found
            assert found.ns == "annotation" and found.href is not None
            base, _, query = found.href.partition("?ann=")
            assert unquote(base) == f"#/p/{PID}/{page}", found.href
            assert query  # it opens on that annotation
            assert "/methodology/doc/" not in found.href


def test_new_reports_the_canonical_carried_path(world):
    """`created` and `applied` name the assigned `@docs/<doc id>.md`; the path
    the user asked for is kept as `requestedPath`."""
    made = _cmd("new", "exec", "--plan", "PLAN-1", "--stage", "s2", "--title", "Two",
                "--apply")  # fmt: skip
    assert made["_exit"] == 0, made
    created = made["data"]["created"][0]
    assert created["path"] == f"@docs/{created['docId']}.md"
    change = next(c for c in made["data"]["changes"] if c["path"].startswith("@docs/"))
    assert change["path"] == created["path"] and change["docId"] == created["docId"]
    assert "requestedPath" in change and change["requestedPath"] != change["path"]
    assert created["absPath"].endswith(created["path"])


def test_storage_is_reported_as_sqlite_for_managed_projects(world):
    shown = data("project", "show", PID)
    assert shown["project"]["layout"] == "managed"
    assert load_registry().projects[PID].storage("ev") == "sqlite"
    assert load_registry().projects[PID].storage("res") == "sqlite"
    with open_view(PID) as view:
        from expnote.research.storage_paths import location_data

        info = location_data(view.context.resolved, view.profile)
        assert info["evidenceLocation"] == info["resultsLocation"] == "sqlite"


def test_init_recovers_from_a_profile_written_before_the_registry_was(tmp_path):
    pid = "half-done"
    state = project_state_dir(pid)
    state.mkdir(parents=True)
    # An earlier attempt got as far as profile.md and died before projects.toml.
    from expnote.research import project_init as pi

    real = pi.register_project

    def die(**kwargs):
        raise OSError("interrupted before the registry was saved")

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(pi, "register_project", die)
        failed = invoke("project", "init", pid, "--apply", "--json")
    assert failed.exit_code != 0 and (state / "profile.md").is_file()
    assert pid not in load_registry().projects
    profile = (state / "profile.md").read_bytes()
    dry = invoke("project", "init", pid, "--json")
    assert dry.exit_code == 4
    body = json.loads(dry.stdout)["data"]
    assert body["profile"]["found"] is True and body["profile"]["willCreate"] is False
    done = invoke("project", "init", pid, "--apply", "--json")
    assert done.exit_code == 0, done.output
    assert real is pi.register_project
    entry = load_registry().projects[pid]
    assert entry.layout == "managed" and entry.carrier == "sqlite"
    assert (state / "profile.md").read_bytes() == profile  # not rewritten
    assert invoke("check", "--project", pid, "--json").exit_code in (0, 1)
    # A profile that names another project is refused, not adopted.
    other = project_state_dir("someone-else")
    other.mkdir(parents=True)
    (other / "profile.md").write_bytes(profile)
    clash = invoke("project", "init", "someone-else", "--apply", "--json")
    assert clash.exit_code == 2
    assert json.loads(clash.stdout)["error"]["code"] == "PROFILE_ID_MISMATCH"


def test_a_missing_revision_and_a_damaged_one_are_told_apart(world):
    from expnote.research.writeback import project_state_dir

    with AnnotationStore.open(PID) as store:
        sha = store.get("discussion_docs", "PLAN-1")["current_sha256"]
    # Remove any workflow revisions/ copy so `revision` exercises SQLite `doc_texts`.
    rev_file = project_state_dir(PID) / "revisions" / f"{sha}.md"
    rev_file.unlink(missing_ok=True)
    ok_run = invoke("revision", sha, "--project", PID, "--json")
    assert ok_run.exit_code == 0
    missing = invoke("revision", "ab" * 32, "--project", PID, "--json")
    assert missing.exit_code == 6
    assert json.loads(missing.stdout)["error"]["code"] == "REVISION_MISSING"
    assert not doctor_findings()
    with closing(sqlite3.connect(store_path(PID))) as conn:
        conn.execute("DROP TRIGGER IF EXISTS doc_texts_no_update")
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='doc_texts'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{name}"')
        conn.execute("UPDATE doc_texts SET body=? WHERE sha256=?", (b"tampered", sha))
        conn.commit()
    damaged = invoke("revision", sha, "--project", PID, "--json")
    assert damaged.exit_code == 6
    assert json.loads(damaged.stdout)["error"]["code"] == "REVISION_INVALID"
    found = doctor_findings()
    assert found and found["status"] == "fail"
    assert any(sha[:12] in line for line in found["items"])
    # Reads of the document itself report `DOC_STORE_DAMAGED`.
    read_damaged = _cmd("read", "PLAN-1")
    assert read_damaged["_exit"] == 6
    assert read_damaged["error"]["code"] == "DOC_STORE_DAMAGED"


def doctor_findings():
    body = _cmd("doctor")
    checks = [c for c in body["data"]["checks"] if c["id"] == "DOC_STORE_DAMAGED"]
    return checks[0] if checks else None


def test_an_annotation_records_the_revision_the_page_shows(world, monkeypatch):
    """A workflow note can show an earlier revision of its version than the
    latest (its reviewed revision, which an amendment leaves on the page): an
    annotation made there is anchored on that revision."""
    from expnote.research.document_model import OverviewDoc

    def doc_of(view, store):
        return load_document(view, "result", "RES--PLAN-1 Demo res", store=store)

    with open_view(PID) as view:
        with AnnotationStore.open(PID) as store, store.transaction():
            res = doc_of(view, store)
            reviewed = res.shown_text(store)
            res.write_body(
                store, res.note.text.replace("Demo res", "Demo result"),
                expected_sha256=res.body_sha256(), actor="cli", source="publish",
                amend=True,
            )  # fmt: skip
    quote = reviewed.strip().splitlines()[-1].strip() or "Demo res"
    with open_view(PID) as view:
        with AnnotationStore.open(PID) as store, store.transaction():
            res = doc_of(view, store)
            assert res.shown_text(store) != reviewed
            latest = res.create_annotation(
                store, body="on the fix", anchor={"exact": "Demo result"},
                expected_sha256=res.body_sha256(),
            )  # fmt: skip
            monkeypatch.setattr(
                OverviewDoc, "shown_text", lambda self, store, version=None: reviewed
            )
            made = res.create_annotation(
                store, body="on the reviewed text", anchor={"exact": quote},
                expected_sha256=res.body_sha256(),
            )  # fmt: skip
    assert (latest["anchor_rev"], made["anchor_rev"]) == (1, 0)
